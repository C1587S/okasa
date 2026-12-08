"""The N² interface matrix: steps on the diagonal, the data one step hands to another off it.

Row i, column j holds the arrays that step i makes and step j reads. Cells below
the diagonal are the feedback zone. The steps come from the plan, in
function number order. A tracked dimension outlines the cells that carry it and
dims the rest. Cell size carries no size.

Folding to fit works on the plan, inside this layout: the largest function groups
become one diagonal cell each until the cell size is 14 px or more.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from okasa.layouts import Layout, register
from okasa.provenance import plan_for
from okasa.provenance.doctext import plan_without_guards
from okasa.provenance.model import Output, PlanDocument, Step
from okasa.provenance.tex import tex_text
from okasa.provenance.text import human_bytes
from okasa.scene.notation import (
    Line,
    Piece,
    draw_formula,
    flow,
    is_math,
    math_piece,
    note_paragraph,
    setting,
    text_piece,
)
from okasa.scene.parts import (
    NOTES_SEE_LEGEND,
    SIZE,
    footer,
    paragraph,
    plan_sentence,
    title_block,
    to_legend,
)
from okasa.scene.planparts import index_entries, index_key, not_drawn, stated_roles
from okasa.scene.primitives import Canvas, Scene
from okasa.scene.text import text_width
from okasa.semantics.stepwords import unchosen_heading
from okasa.themes import Theme

MARGIN = 32.0
NATURAL = 1400.0
C_MIN, C_MAX = 14.0, 96.0
CAP = 11.0  # caption
TAG = 14.0
BAR = 6.0
BAR_MAX = 48.0
LIST_PITCH = 14.0
SUBTITLE = (
    "Steps on the diagonal. Row i, column j: data from step i to step j. Below the diagonal: "
)


# ------------------------------------------------------------------ units


@dataclass
class _Unit:
    """One diagonal cell: a step, or a function group folded into one."""

    number: str
    title: str
    group: int
    steps: list[Step]
    ids: list[str]
    folded: bool = False
    count: int = 1
    ops: str = ""
    outputs: list[Output] = field(default_factory=list)


@dataclass
class _Track:
    dim: str
    label: str
    enters: list[str]
    removed: list[str]
    kept: list[str]
    carriers: set[str]  # step ids that take or make the dimension
    out_carry: set[str]  # step ids whose outputs carry it


def _folded_nodes(model: Any) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for node in model.nodes:
        meta = getattr(node.spec, "meta", None)
        if isinstance(meta, dict) and isinstance(meta.get("folded"), dict):
            out[node.id] = meta["folded"]
    return out


def _group_title(plan: PlanDocument, number: int) -> str:
    for g in plan.groups:
        if g.number == number:
            return str(g.title)
    return f"Group {number}"


def _make_units(
    model: Any, plan: PlanDocument, fold: frozenset[int]
) -> tuple[list[_Unit], dict[int, int]]:
    """Units in plan order. ``fold`` are group numbers folded to fit."""
    folded = _folded_nodes(model)
    by_group = {int(str(m["group"]).split(".")[0]): (nid, m) for nid, m in folded.items()}
    units: list[_Unit] = []
    where: dict[int, _Unit] = {}
    sizes: dict[int, int] = {}
    for step in plan.steps:
        sizes[step.group] = sizes.get(step.group, 0) + 1
        if step.id in folded:
            meta = folded[step.id]
            unit = _Unit(
                f"{step.group}.0",
                str(meta.get("title") or step.title),
                step.group,
                [step],
                [step.id],
                True,
                int(meta.get("steps") or 1),
            )
            units.append(unit)
            continue
        if step.group in by_group or step.group in fold:
            found = where.get(step.group)
            if found is None:
                if step.group in by_group:
                    nid, meta = by_group[step.group]
                    title, ids = str(meta.get("title") or ""), [nid]
                else:
                    title, ids = _group_title(plan, step.group), []
                found = _Unit(f"{step.group}.0", title, step.group, [], ids, True, 0)
                where[step.group] = found
                units.append(found)
            unit = found
            unit.steps.append(step)
            unit.count += 1
            unit.ids.append(step.id)
            continue
        units.append(
            _Unit(step.number, step.title, step.group, [step], [step.id], False, 1, step.op)
        )
    for unit in units:
        seen: set[str] = set()
        for step in unit.steps:
            for out in step.outputs:
                if out.name not in seen:
                    seen.add(out.name)
                    unit.outputs.append(out)
                    unit.ids.append(out.name)
        if unit.folded and unit.steps and len(unit.steps) == 1 and unit.count == 1:
            unit.count = 1
    return units, sizes


# ------------------------------------------------------------------ interfaces


def _producers(plan: PlanDocument) -> tuple[dict[str, list[int]], dict[str, int]]:
    by_name: dict[str, list[int]] = {}
    by_id: dict[str, int] = {}
    for i, step in enumerate(plan.steps):
        by_id[step.id] = i
        for out in step.outputs:
            by_name.setdefault(out.name, []).append(i)
    return by_name, by_id


def _step_edges(plan: PlanDocument) -> dict[tuple[int, int], list[Output]]:
    """For a pair of steps (i, j): the outputs of i that j reads."""
    by_name, by_id = _producers(plan)
    edges: dict[tuple[int, int], list[Output]] = {}
    for j, step in enumerate(plan.steps):
        for name in step.inputs:
            found: list[tuple[int, Output]] = []
            if name in by_name:
                for i in by_name[name]:
                    found += [(i, o) for o in plan.steps[i].outputs if o.name == name]
            elif name in by_id:
                i = by_id[name]
                found = [(i, o) for o in plan.steps[i].outputs]
            for i, out in found:
                if i != j and out not in edges.setdefault((i, j), []):
                    edges[(i, j)].append(out)
    return edges


def _cells(plan: PlanDocument, units: list[_Unit]) -> dict[tuple[int, int], list[Output]]:
    index: dict[str, int] = {}
    for k, unit in enumerate(units):
        for step in unit.steps:
            index[step.id] = k
    cells: dict[tuple[int, int], list[Output]] = {}
    for (a, b), outs in _step_edges(plan).items():
        i, j = index[plan.steps[a].id], index[plan.steps[b].id]
        if i == j:
            continue
        bucket = cells.setdefault((i, j), [])
        for out in outs:
            if all(o.name != out.name for o in bucket):
                bucket.append(out)
    return cells


# ------------------------------------------------------------------ tracking


def _carries(out: Output, dim: str) -> bool:
    return any(d.name == dim for d in out.dims)


def _default_dim(plan: PlanDocument) -> str | None:
    """The ensemble dimension that reaches the latest step.

    Without an ensemble role, a dimension of role ``other`` that a step removes.
    """
    removed: dict[str, int] = {}
    reach: dict[str, int] = {}
    for i, step in enumerate(plan.steps):
        for out in step.outputs:
            for d in out.dims:
                reach[d.name] = i
        for t in step.transform:
            if t.kind in ("reduce", "contract-into"):
                reach[t.dim] = i
            if t.kind == "reduce":
                removed[t.dim] = i
    pool = [d.name for d in plan.dims if d.role == "ensemble"]
    if not pool:
        pool = [d.name for d in plan.dims if d.role == "other" and d.name in removed]
    best: str | None = None
    for name in pool:
        if name in reach and (best is None or reach[name] > reach[best]):
            best = name
    return best


def _track(plan: PlanDocument, dim: str, role: str | None = None) -> _Track:
    spec = plan.dim(dim)
    role = role if role and role != "other" else None
    role = role or (spec.role if spec is not None and spec.role != "other" else "dimension")
    edges = _step_edges(plan)
    steps = plan.steps
    out_carry = {s.id for s in steps if any(_carries(o, dim) for o in s.outputs)}
    removes = {
        s.id
        for s in steps
        if any(t.dim == dim and t.kind in ("reduce", "contract-into") for t in s.transform)
    }
    feeds_in: dict[int, bool] = {}
    for (_, j), outs in edges.items():
        if any(_carries(o, dim) for o in outs):
            feeds_in[j] = True
    enters = [s.number for j, s in enumerate(steps) if s.id in out_carry and not feeds_in.get(j)]
    onward = {
        i
        for (i, j), outs in edges.items()
        if steps[j].id in out_carry and any(_carries(o, dim) for o in outs)
    }
    kept = [s.number for i, s in enumerate(steps) if s.id in out_carry and i not in onward]
    taken = {steps[j].id for j in feeds_in}
    return _Track(
        dim,
        f"{dim} ({role})",
        enters,
        [s.number for s in steps if s.id in removes],
        kept,
        out_carry | removes | taken,
        out_carry,
    )


def _key_sentence(tr: _Track) -> str:
    parts = []
    if tr.enters:
        parts.append(f"Enters at {', '.join(tr.enters)}.")
    if tr.removed:
        parts.append(f"Removed at {', '.join(tr.removed)}.")
    if tr.kept:
        parts.append(f"Kept to {', '.join(tr.kept)}.")
    parts.append("Everything else is dimmed.")
    return " ".join(parts)


# ------------------------------------------------------------------ sizing


def _step(xm: float, ym: float, k: int, cs: float) -> str:
    return f"L{xm + k * cs:.2f},{ym + k * cs:.2f} L{xm + k * cs:.2f},{ym + (k + 1) * cs:.2f}"


def _fit_c(avail: float, n: int) -> float:
    return float(min(C_MAX, max(0, math.floor(avail / max(n, 1)))))


@dataclass
class _Metrics:
    full_labels: bool
    c: float
    num_w: float
    label_w: float
    deg_w: float
    width: float
    bars: bool = False


def _metrics(units: list[_Unit], width: float | None, tagged: bool) -> _Metrics:
    n = len(units)
    target = width or NATURAL
    nums = max((text_width(u.number, 12, "mono") for u in units), default=22.0)
    num_w = max(36.0, nums + (26.0 if tagged else 4.0))
    titles = max((text_width(u.title, 12, "sans") for u in units), default=0.0)
    full_w = num_w + 8 + titles
    bars = width is None or width >= 1000  # degree bars: 6 px a step, 48 px at most
    deg = 20.0 + 4 + BAR_MAX if bars else 20.0
    wide = bars and full_w <= 300 + num_w
    if wide:
        c = _fit_c(target - 2 * MARGIN - full_w - 8 - deg, n)
        if c >= C_MIN:
            total = 2 * MARGIN + full_w + n * c + 8 + deg
            return _Metrics(
                True, c, num_w, full_w, deg, max(total, 560.0) if width is None else width, True
            )
    c = _fit_c(target - 2 * MARGIN - num_w - 8 - deg, n)
    return _Metrics(
        False,
        c,
        num_w,
        num_w,
        deg,
        width or max(560.0, 2 * MARGIN + num_w + n * max(c, C_MIN) + 8 + deg),
        bars,
    )


# ------------------------------------------------------------------ drawing helpers


def _tag(canvas: Canvas, theme: Theme, x: float, y: float) -> None:
    c = theme.colors
    g = canvas.group(role="tag")
    g.rect(x, y, TAG, TAG, fill=c.card, stroke=c.track, sw=1.25, rx=2)
    g.text(
        x + TAG / 2, y + 11, "1", size=CAP, fill=c.ink, family="mono", weight=600, anchor="middle"
    )


def _letters(plan: PlanDocument, out: Output) -> str:
    sym = {d.name: (d.symbol or d.name[:1]) for d in plan.dims}
    return ",".join(sym.get(d.name, d.name[:1]) for d in out.dims)


def _plain(text: str | None) -> str | None:
    """Words without raw markup or a code id, else ``None``."""
    if text and not any(m in text for m in ("^", "_", "\\", "{", "}")):
        return str(text)
    return None


def _array_names(model: Any, out: Output) -> tuple[str | None, str]:
    """``(tex, words)`` of an array: the spec's symbol and its short name or label.

    A node that is an operation has no array symbol of its own. Then the plan's symbol
    stands in when it is plain, so no code id is ever printed.
    """
    try:
        node = model.node(out.name)
    except KeyError:
        node = None
    spec = node.spec if node is not None else None
    tex = None
    if spec is not None and getattr(node, "kind", "data") != "op":
        raw = getattr(spec, "symbol", None)
        tex = str(raw) if raw and is_math(raw) else None
    if tex is None and _plain(out.symbol):
        tex = str(out.symbol)
    words = ""
    if spec is not None:
        words = _plain(getattr(spec, "short", None)) or _plain(getattr(spec, "label", None)) or ""
    return tex, words


def _fit_words(words: str, room: float, size: float) -> str:
    """The words, cut with an ellipsis so they fit ``room``."""
    while words and text_width(words, size, "sans") > room:
        words = words[:-2].rstrip() + "…" if len(words) > 2 else ""
    return words


@dataclass
class _Entry:
    num: str
    text: str
    head: bool = False
    dim: bool = False
    pieces: list[Piece] | None = None


def _entry_lines(e: _Entry, num_w: float, col_w: float) -> list[Line]:
    pieces = e.pieces or [text_piece(e.text, CAP, weight=600 if e.head else 400)]
    return flow(pieces, max(col_w - num_w, 40.0)) or [Line((text_piece("", CAP),))]


def _two_columns(
    canvas: Canvas, theme: Theme, x: float, y: float, width: float, entries: list[_Entry]
) -> float:
    """Draw entries in two columns, in reading order. Return the y below."""
    c = theme.colors
    gap = 24.0
    col_w = (width - gap) / 2
    num_w = max((text_width(e.num, CAP, "mono") + 8 for e in entries), default=0.0)
    heights = [len(_entry_lines(e, num_w, col_w)) * LIST_PITCH for e in entries]
    half, run, split = sum(heights) / 2, 0.0, len(entries)
    for k, h in enumerate(heights):
        if run + h / 2 > half:
            split = k
            break
        run += h
    if 0 < split < len(entries) and entries[split - 1].head:
        split -= 1
    ends = [y, y]
    for k, e in enumerate(entries):
        col = 0 if k < split else 1
        if k == split:
            ends[1] = y
        cy = ends[col]
        cx = x + col * (col_w + gap)
        fill = c.muted if e.dim else c.ink
        if e.num:
            canvas.text(
                cx, cy, e.num, size=CAP, fill=fill, family="mono", weight=600 if e.head else 400
            )
        for line in _entry_lines(e, num_w, col_w):
            line.draw(canvas, cx + num_w, cy, fill=fill)
            cy += LIST_PITCH
        ends[col] = cy
    return max(ends)


def _footer(
    scene: Scene,
    model: Any,
    theme: Theme,
    x: float,
    y: float,
    width: float,
    detail: str,
    extra: list[str],
    shows_size: bool,
) -> float:
    """The shared footer. The ``?`` sentence goes when no cell or list line shows a size."""
    plan = plan_sentence(model)
    if shows_size or not plan or not model.spec.schematic:
        return footer(scene, model, theme, x=x, y=y, width=width, detail=detail, extra=extra)
    c = theme.colors
    g = scene.group(role="footer")
    g.line(x, y, x + width, y, stroke=c.hair, sw=1)
    lines = [f"Schematic. {plan}", *model.spec.caveats]
    if detail == "full":
        lines.extend(model.spec.notes)
    lines.extend(extra)
    if len(lines) > 1 and to_legend(*lines[1:]):  # a preset keeps only the plan line
        lines = [lines[0], NOTES_SEE_LEGEND]
    cursor = y + 20
    for line in lines:
        cursor = note_paragraph(g, x, cursor, line, width, size=SIZE["small"], fill=c.muted)
    return cursor


# ------------------------------------------------------------------ the layout


@register("n2")
class N2(Layout):
    """N² interface matrix: steps on the diagonal, the data between steps off it."""

    supports = {"flow"}
    tracks = True

    def build(self, model: Any, *, detail: Any, theme: Theme) -> Scene:
        self._unnamed: dict[str, str] = {}  # symbol to name, for cells too small for the name
        plan = plan_without_guards(plan_for(model))  # a guard is a line of the footer
        tracked = self._tracked(plan)
        roles = {name: role for name, _, role in index_entries(model, plan)}
        tr = _track(plan, tracked, roles.get(tracked)) if tracked else None
        fold: set[int] = set()
        units, sizes = _make_units(model, plan, frozenset(fold))
        while True:
            cells = _cells(plan, units)
            metrics = _metrics(units, self.width, tr is not None)
            if metrics.c >= C_MIN:
                break
            open_groups = {u.group for u in units if not u.folded}
            counts = {
                g: sizes.get(g, 0) for g in open_groups if sum(1 for u in units if u.group == g) > 1
            }
            if not counts:
                break
            fold.add(max(sorted(counts), key=lambda g: counts[g]))
            units, sizes = _make_units(model, plan, frozenset(fold))
        scene = Scene(
            theme=theme,
            title=model.title,
            desc=f"N² interface matrix of {len(units)} steps. Schematic.",
        )
        extra = []
        if fold:
            extra.append("Folded to fit: " + ", ".join(f"{g}.0" for g in sorted(fold)) + ".")
        extra.append("Cell size carries no size.")
        if metrics.c < C_MIN or not units:
            self._list_only(scene, model, plan, theme, units, metrics, detail, extra)
        else:
            self._matrix(scene, model, plan, theme, units, cells, metrics, detail, tr, extra)
        return scene.fit()

    # ----------------------------------------------------------- options

    def _tracked(self, plan: PlanDocument) -> str | None:
        ids = self.track_ids
        if not ids:
            return _default_dim(plan)
        kind, _, name = ids[0].partition(":")
        if kind != "dim":
            raise ValueError(f"n2 tracks a dimension: use dim:<name>, not {ids[0]!r}")
        known = [d.name for d in plan.dims]
        if name not in known:
            raise ValueError(f"the plan has no dimension {name!r}. Dimensions: {', '.join(known)}")
        return name

    # ----------------------------------------------------------- title

    def _head(
        self,
        scene: Scene,
        model: Any,
        theme: Theme,
        metrics: _Metrics,
        sentence: str,
        tr: _Track | None,
    ) -> float:
        c = theme.colors
        w = metrics.width - 2 * MARGIN
        top = title_block(scene, model, theme, width=w, detail="minimal")
        g = scene.group(role="subtitle")
        y = paragraph(g, MARGIN, top - 2, sentence, w, size=SIZE["subtitle"], fill=c.muted)
        if tr is not None:
            y += 4
            _tag(g, theme, MARGIN, y - 11)
            x = MARGIN + TAG + 8
            g.path(
                f"M{x:.2f},{y - 4.5:.2f} L{x + 28:.2f},{y - 4.5:.2f}",
                stroke=c.track,
                sw=theme.strokes.track,
            )
            x += 36
            g.text(x, y, tr.label, size=SIZE["subtitle"], fill=c.ink)
            y = paragraph(
                g, MARGIN, y + 18, _key_sentence(tr), w, size=SIZE["subtitle"], fill=c.muted
            )
        return y + 8

    # ----------------------------------------------------------- list only

    def _list_only(
        self,
        scene: Scene,
        model: Any,
        plan: PlanDocument,
        theme: Theme,
        units: list[_Unit],
        metrics: _Metrics,
        detail: str,
        extra: list[str],
    ) -> None:
        c = theme.colors
        metrics.width = self.width or 700.0
        y = self._head(
            scene,
            model,
            theme,
            metrics,
            (
                f"Matrix not drawn: {len(units)} steps do not fit at this width. "
                "The steps are listed."
                if units
                else "The plan has no steps."
            ),
            None,
        )
        g = scene.group(role="matrix")
        entries = [_Entry(u.number, f"{u.title}{self._count(u)}") for u in units]
        y = _two_columns(g, theme, MARGIN, y + 8, metrics.width - 2 * MARGIN, entries)
        y = self._dims_key(scene, model, plan, theme, y + 8, metrics.width - 2 * MARGIN)
        y = self._leftover(scene, model, theme, units, y, metrics.width - 2 * MARGIN)
        _footer(
            scene, model, theme, MARGIN, y + 12, metrics.width - 2 * MARGIN, detail, extra, False
        )
        del c

    def _dims_key(
        self, scene: Scene, model: Any, plan: PlanDocument, theme: Theme, y: float, width: float
    ) -> float:
        """The shared index key: letter, name, role."""
        entries, stated = index_entries(model, plan), stated_roles(model, plan)
        return index_key(scene, entries, theme, x=MARGIN, y=y, width=width, stated=stated)

    def _leftover(
        self,
        scene: Scene,
        model: Any,
        theme: Theme,
        units: list[_Unit],
        y: float,
        width: float = 636.0,
    ) -> float:
        """Name the nodes of the flow that no step of the plan makes or reads."""
        drawn = {i for u in units for i in u.ids}
        rest = [n for n in model.nodes if n.id not in drawn]
        heading = unchosen_heading(model)
        return not_drawn(scene, rest, theme, x=MARGIN, y=y, width=width, size=CAP, heading=heading)

    @staticmethod
    def _count(u: _Unit) -> str:
        return f" · {u.count} {'step' if u.count == 1 else 'steps'}" if u.folded else ""

    # ----------------------------------------------------------- matrix

    def _matrix(
        self,
        scene: Scene,
        model: Any,
        plan: PlanDocument,
        theme: Theme,
        units: list[_Unit],
        cells: dict[tuple[int, int], list[Output]],
        m: _Metrics,
        detail: str,
        tr: _Track | None,
        extra: list[str],
    ) -> None:
        c = theme.colors
        n, cs = len(units), m.c
        back = sum(1 for (i, j) in cells if i > j)
        sentence = SUBTITLE + (
            "empty." if not back else f"{back} interface{' goes' if back == 1 else 's go'} back."
        )
        y0 = self._head(scene, model, theme, m, sentence, tr)
        dimming = tr is not None
        carriers = tr.carriers if tr else set()
        out_carry = tr.out_carry if tr else set()

        def unit_on(u: _Unit) -> bool:
            return any(s.id in carriers for s in u.steps)

        def cell_on(i: int, j: int) -> bool:
            return tr is not None and any(_carries(o, tr.dim) for o in cells[(i, j)])

        # header rows
        col_nums = cs >= 28
        head_rows = 1 + (1 if col_nums else 0)
        xm = MARGIN + m.label_w + 8
        ym = y0 + 16 * head_rows + 4
        g = scene.group(role="matrix")
        # feedback zone
        if back or n > 1:
            if theme.family == "math":
                pts = [f"M{xm:.2f},{ym + cs:.2f}"]
                for k in range(1, n):
                    pts.append(_step(xm, ym, k, cs))
                g.path(" ".join(pts), stroke=c.hair, sw=0.75)
            elif n > 1:
                pts = [f"M{xm:.2f},{ym + cs:.2f}"]
                for k in range(1, n):
                    pts.append(_step(xm, ym, k, cs))
                pts.append(f"L{xm:.2f},{ym + n * cs:.2f} Z")
                g.path(" ".join(pts), fill=c.faint, stroke=None)
        # grid
        for k in range(n + 1):
            g.line(xm, ym + k * cs, xm + n * cs, ym + k * cs, stroke=c.hair, sw=0.75)
            g.line(xm + k * cs, ym, xm + k * cs, ym + n * cs, stroke=c.hair, sw=0.75)
        # group frames and numbers
        start = 0
        while start < n:
            end = start
            while end + 1 < n and units[end + 1].group == units[start].group:
                end += 1
            span = (end - start + 1) * cs
            if end > start:
                g.rect(xm + start * cs, ym + start * cs, span, span, stroke=c.edge, sw=1)
            if span >= 32:
                g.text(
                    xm + start * cs + 2,
                    y0 + 11 + 4,
                    f"{units[start].group}.0",
                    size=CAP,
                    fill=c.muted,
                    family="mono",
                )
            start = end + 1
        if col_nums:
            for j, u in enumerate(units):
                on = not dimming or unit_on(u)
                g.text(
                    xm + (j + 0.5) * cs,
                    y0 + 16 + 11 + 4,
                    u.number,
                    size=CAP,
                    fill=c.ink if on else c.muted,
                    family="mono",
                    anchor="middle",
                )
        # rows: labels, diagonal, cells
        nonempty = 0
        needs_list = False
        shows_size = False
        for i, u in enumerate(units):
            ry = ym + i * cs
            on = not dimming or unit_on(u)
            fill = c.ink if on else c.muted
            lab = scene.group(role="label")
            lab.text(
                MARGIN + m.num_w - 4,
                ry + cs / 2 + 4,
                u.number,
                size=12,
                fill=fill,
                family="mono",
                anchor="end",
            )
            if m.full_labels:
                lab.text(
                    xm - 6,
                    ry + cs / 2 + 4,
                    u.title + self._count(u),
                    size=12,
                    fill=fill,
                    anchor="end",
                )
            node: Canvas = scene
            for nid in dict.fromkeys(u.ids):
                node = node.group(node=nid, role="node")
            self._diagonal(node, theme, u, xm + i * cs, ry, cs, detail, on, dimming)
            for j in range(n):
                if (i, j) not in cells:
                    continue
                nonempty += 1
                sq = self._cell(
                    g,
                    theme,
                    model,
                    plan,
                    cells[(i, j)],
                    xm + j * cs,
                    ry,
                    cs,
                    cell_on(i, j),
                    dimming,
                    tr,
                )
                needs_list = needs_list or sq
            # degrees
            outd = sum(1 for j in range(n) if (i, j) in cells)
            self._degree_row(g, theme, xm + n * cs + 6, ry, cs, outd, m.bars, fill)
        # tags
        if tr is not None:
            for i, u in enumerate(units):
                first = any(s.number in tr.enters for s in u.steps)
                outs = sum(1 for j in range(n) if (i, j) in cells and cell_on(i, j))
                if first or outs >= 2:
                    _tag(scene, theme, MARGIN, ym + i * cs + (cs - TAG) / 2)
        # in degrees
        yb = ym + n * cs + 4
        g.text(MARGIN + m.num_w - 4, yb + 11, "in", size=CAP, fill=c.muted, anchor="end")
        g.text(xm + n * cs + 6, ym - 5, "out", size=CAP, fill=c.muted)
        bottom = yb + 14
        for j, u in enumerate(units):
            ind = sum(1 for i in range(n) if (i, j) in cells)
            on = not dimming or unit_on(u)
            g.text(
                xm + (j + 0.5) * cs,
                yb + 11,
                str(ind),
                size=CAP,
                fill=c.ink if on else c.muted,
                family="mono",
                anchor="middle",
            )
            if m.bars and ind:
                L = min(BAR * ind, BAR_MAX) if ind <= 8 else BAR_MAX
                g.rect(xm + (j + 0.5) * cs - BAR / 2, yb + 16, BAR, L, fill=c.edge)
                bottom = max(bottom, yb + 16 + L)
        y = bottom + 20
        w = m.width - 2 * MARGIN
        # lists
        if needs_list:
            entries = self._interfaces(model, plan, units, cells, detail, cell_on, dimming)
            shows_size = detail == "full" and bool(entries)
            if entries:
                y = _two_columns(scene, theme, MARGIN, y, w, entries) + 12
        if not m.full_labels:
            entries = []
            last = None
            for u in units:
                if u.group != last:
                    last = u.group
                    entries.append(_Entry(f"{u.group}.0", _group_title(plan, u.group), head=True))
                entries.append(_Entry(u.number, u.title + self._count(u)))
            y = _two_columns(scene, theme, MARGIN, y, w, entries) + 12
        else:
            names = "  ".join(
                f"{k}.0 {_group_title(plan, k)}" for k in dict.fromkeys(u.group for u in units)
            )
            y = paragraph(scene, MARGIN, y, names, w, size=CAP, fill=c.muted, line_height=1.3) + 8
        if self._unnamed:  # the names a cell had no room for, by symbol
            words = "Arrays. " + " · ".join(f"{k} {v}" for k, v in self._unnamed.items())
            y = paragraph(scene, MARGIN, y, words, w, size=CAP, fill=c.muted, line_height=1.3) + 8
        y = self._dims_key(scene, model, plan, theme, y, w)
        y = self._leftover(scene, model, theme, units, y, w)
        _footer(scene, model, theme, MARGIN, y, w, detail, extra, shows_size)
        del nonempty, out_carry

    def _diagonal(
        self,
        g: Canvas,
        theme: Theme,
        u: _Unit,
        x: float,
        y: float,
        cs: float,
        detail: str,
        on: bool,
        dimming: bool,
    ) -> None:
        c = theme.colors
        if on:
            stroke, sw = (c.track if dimming else c.ink), 1.5
        else:
            stroke, sw = c.edge, 0.75
        g.rect(
            x + 0.75,
            y + 0.75,
            cs - 1.5,
            cs - 1.5,
            fill=c.card,
            stroke=stroke,
            sw=sw,
            rx=theme.radius.card,
        )
        fill = c.ink if on else c.muted
        if cs >= 28:
            top = y + cs / 2 + (0 if cs < 48 else -4)
            g.text(
                x + cs / 2, top + 4, u.number, size=CAP, fill=fill, family="mono", anchor="middle"
            )
            if cs >= 48:
                sub = (
                    f"{u.count} steps"
                    if u.folded
                    else (u.ops if detail in ("full", "minimal") else "")
                )
                if sub and text_width(sub, CAP, "mono") <= cs - 8:
                    g.text(
                        x + cs / 2,
                        top + 18,
                        sub,
                        size=CAP,
                        fill=c.muted,
                        family="mono",
                        anchor="middle",
                    )

    def _degree_row(
        self,
        g: Canvas,
        theme: Theme,
        x: float,
        y: float,
        cs: float,
        deg: int,
        bars: bool,
        fill: str,
    ) -> None:
        c = theme.colors
        g.text(x, y + cs / 2 + 4, str(deg), size=CAP, fill=fill, family="mono")
        if bars and deg:
            L = BAR_MAX if deg > 8 else BAR * deg
            g.rect(x + 20, y + cs / 2 - BAR / 2, L, BAR, fill=c.edge)

    def _cell(
        self,
        g: Canvas,
        theme: Theme,
        model: Any,
        plan: PlanDocument,
        outs: list[Output],
        x: float,
        y: float,
        cs: float,
        on: bool,
        dimming: bool,
        tr: _Track | None,
    ) -> bool:
        """Draw a non-empty cell. Return True when it shows only a square or a count."""
        c = theme.colors
        ink = c.ink if (on or not dimming) else c.muted
        mid_x, mid_y = x + cs / 2, y + cs / 2
        room = cs - 8
        names = [_array_names(model, o) for o in outs]
        mode = "square"
        text = ""
        formula = None
        caption = ""
        if cs >= 48 and all(tex for tex, _ in names):
            parts = []
            for o, (tex, _) in zip(outs, names, strict=True):
                assert tex is not None
                simple = "_" not in tex and "," not in tex and " " not in tex
                letters = _letters(plan, o)
                parts.append(f"{tex}_{{{letters}}}" if simple and letters else tex)
            for source in (", ".join(parts), ", ".join(t or "" for t, _ in names)):
                made = setting(source, 14.0)
                if made.box is not None and made.width <= room:
                    mode, formula = "formula", made
                    break
            if formula is not None and cs >= 80 and len(outs) == 1 and len(names[0][1]) > 2:
                # a name is printed whole or not at all: the key under the matrix names it
                words = names[0][1]
                if text_width(words, CAP, "sans") <= room:
                    caption = words
                else:
                    self._unnamed.setdefault(tex_text(names[0][0] or ""), words)
        if mode == "square":
            words = ", ".join(w for _, w in names if w)
            if cs >= 28 and len(words.split(", ")) == len(outs) and words:
                size = 12 if cs >= 48 else CAP
                if text_width(words, size, "sans") <= room:
                    mode, text = "label", words
                    caption = ""
            if (
                mode == "square"
                and cs >= 28
                and len(outs) > 1
                and text_width(str(len(outs)), CAP, "mono") <= room
            ):
                mode, text = "count", str(len(outs))
        if mode == "square":
            half = 3.0
            g.rect(
                mid_x - half,
                mid_y - half,
                2 * half,
                2 * half,
                fill=ink if (on or not dimming) else c.edge,
            )
            if on and dimming:
                g.rect(mid_x - 5, mid_y - 5, 10, 10, stroke=c.track, sw=1.5)
            return True
        g.rect(
            x + 3,
            y + 3,
            cs - 6,
            cs - 6,
            fill=c.card,
            stroke=c.edge,
            sw=1 if (on or not dimming) else 0.75,
        )
        if formula is not None:
            lift = 6 if caption else 0
            draw_formula(g, formula, mid_x - formula.width / 2, mid_y + 5 - lift, fill=ink)
            if caption:
                g.text(mid_x, mid_y + 20, caption, size=CAP, fill=c.muted, anchor="middle")
        elif mode == "label":
            size = 12 if cs >= 48 else CAP
            g.text(mid_x, mid_y + 4, text, size=size, fill=ink, anchor="middle")
        else:
            g.text(mid_x, mid_y + 4, text, size=CAP, fill=ink, family="mono", anchor="middle")
        if on and dimming:
            g.rect(x + 1, y + 1, cs - 2, cs - 2, stroke=c.track, sw=1.5)
        return mode == "count"

    def _interfaces(
        self,
        model: Any,
        plan: PlanDocument,
        units: list[_Unit],
        cells: dict[tuple[int, int], list[Output]],
        detail: str,
        cell_on: Any,
        dimming: bool,
    ) -> list[_Entry]:
        """One entry per cell: each array as symbol and, in full detail, its own shape."""
        out: list[_Entry] = []
        for (i, j), outs in sorted(cells.items()):
            pieces: list[Piece] = []
            for k, o in enumerate(outs):
                tex, words = _array_names(model, o)
                last = k == len(outs) - 1
                mark = "" if last else ";"
                if tex:
                    pieces.append(math_piece(tex, CAP + 1))
                else:
                    pieces.append(text_piece(words or "array", CAP))
                if detail == "full":
                    shape = f"[{_letters(plan, o)}] {human_bytes(o.bytes)}"
                    pieces.append(text_piece(shape + mark, CAP, glue=True))
                elif mark:
                    pieces.append(text_piece(mark, CAP, glue=True))
            out.append(
                _Entry(
                    f"{units[i].number} → {units[j].number}",
                    "",
                    dim=dimming and not cell_on(i, j),
                    pieces=pieces,
                )
            )
        return out
