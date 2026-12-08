"""Small multiples: the same flow for several configs or plans, at one scale.
This module is internal.

Each panel draws the steps of its plan as boxes joined by the data edges of the plan,
never by the step order. A box sits one column after the last step it reads. A step
that reads two arrays has two arrows, and a step read by two steps forks. Two steps on
separate inputs have no arrow between them. One size line sits under each box. Every
panel is compared with the first by the plan diff and marked as ``okasa diff`` marks
it: weight and ``Δ``, no hue.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from okasa.provenance.diff import PlanDiff, diff_plans
from okasa.provenance.files import found_path
from okasa.provenance.model import Output, PlanDocument, Step
from okasa.provenance.text import _symbols, compact_key, human_bytes
from okasa.scene.primitives import Canvas, Scene, Span
from okasa.scene.text import text_width, wrap
from okasa.themes import Theme

__all__ = ["MULTIPLES_KEY", "Layout", "Panel", "build_panels", "draw_multiples", "slots_of"]

NO_MATCH = "no step matches the reference"
MULTIPLES_KEY = "Δ differs from the first panel. Unchanged steps are dimmed."
_BODY, _CAPTION, _HEADING = 12.0, 11.0, 13.0
_BOX_H, _ARROW, _MIN_BOX = 40.0, 22.0, 56.0
_MARGIN, _GAP = 32.0, 24.0
_SIZE_BASE = 14.0  # the baseline of the size line below the box
_LINE = 14.0
_MAX_KEYS = 3
_MAX_AUTO = 1600.0


@dataclass
class Panel:
    """One panel: a plan, its name, the keys that differ and its diff against the first."""

    name: str
    plan: PlanDocument
    source: str
    diff: PlanDiff | None = None
    values: dict[str, str] = field(default_factory=dict)
    slot: dict[str, str] = field(default_factory=dict)
    matched: bool = True

    @property
    def steps(self) -> dict[str, Step]:
        """Steps by slot: the id of the reference step they match, else their own id."""
        return {self.slot.get(s.id, s.id): s for s in self.plan.steps}


@dataclass(frozen=True)
class Layout:
    """Geometry shared by every panel: box width, grid and wrapping."""

    box_w: float
    cols: int
    panel_w: float
    columns: int
    size_lines: int
    key_lines: int
    note_lines: int = 0
    gap_lines: int = 0
    extra_lines: int = 0
    lanes: int = 1
    grids: tuple[Grid, ...] = ()


@dataclass(frozen=True)
class Grid:
    """Where each step sits: a column and a lane, and the data edges between steps."""

    cell: dict[str, tuple[int, int]]
    edges: tuple[tuple[str, str], ...]
    cols: int
    lanes: int


def grid_of(panel: Panel) -> Grid:
    """Columns and lanes for the data edges of one plan, in terms of its own step ids.

    A step sits one column after the last step it reads. A step that nothing reads soon,
    such as a load, moves to the column before its first reader, so that it sits next to it.
    Lanes follow the lanes of the steps a step reads. A long edge runs in the lane of its
    reader, and no box sits on that run.
    """
    slots = [st.id for st in panel.plan.steps]
    idx = {sid: i for i, sid in enumerate(slots)}
    parents: dict[str, list[str]] = {sid: [] for sid in slots}
    children: dict[str, list[str]] = {sid: [] for sid in slots}
    edges: list[tuple[str, str]] = []
    made = {o.name: st for st in panel.plan.steps for o in st.outputs}
    for step in panel.plan.steps:
        for name in step.inputs:
            maker = made.get(name)
            if maker is None or idx[maker.id] >= idx[step.id] or maker.id in parents[step.id]:
                continue
            parents[step.id].append(maker.id)
            children[maker.id].append(step.id)
            edges.append((maker.id, step.id))
    col: dict[str, int] = {}
    for sid in slots:
        col[sid] = 1 + max((col[p] for p in parents[sid]), default=-1)
    for sid in reversed(slots):
        if children[sid]:
            col[sid] = max(col[sid], min(col[c] for c in children[sid]) - 1)
    late = {
        sid for sid in slots if not parents[sid] and any(len(parents[c]) > 1 for c in children[sid])
    }
    lane: dict[str, int] = {}
    taken: set[tuple[int, int]] = set()

    def run(a: str, b: str, at: int) -> list[tuple[int, int]]:
        """The cells a long edge from ``a`` to ``b`` passes over, in the lane ``at``."""
        return [(c, at) for c in range(col[a] + 1, col[b])]

    def free(sid: str, at: int) -> bool:
        if (col[sid], at) in taken:
            return False
        cells = [cell for p in parents[sid] if p in lane for cell in run(p, sid, at)]
        cells += [cell for k in children[sid] if k in lane for cell in run(sid, k, lane[k])]
        return not any(cell in taken for cell in cells)

    def place(sid: str, target: float) -> None:
        order = sorted(range(len(slots) + 1), key=lambda at: (abs(at - target), at))
        at = next((a for a in order if free(sid, a)), order[-1])
        lane[sid] = at
        taken.add((col[sid], at))
        for p in parents[sid]:
            if p in lane:
                taken.update(run(p, sid, at))
        for k in children[sid]:
            if k in lane:
                taken.update(run(sid, k, lane[k]))

    for sid in sorted(slots, key=lambda s: (col[s], idx[s])):
        if sid not in late:
            known = [lane[p] for p in parents[sid] if p in lane]
            place(sid, math.floor(sum(known) / len(known)) if known else 0.0)
    for sid in sorted(late, key=lambda s: idx[s]):
        kids = [lane[c] for c in children[sid] if c in lane]
        place(sid, sum(kids) / len(kids) if kids else 0.0)
    cell = {sid: (col[sid], lane[sid]) for sid in slots}
    return Grid(
        cell,
        tuple(edges),
        1 + max(col.values(), default=0),
        1 + max(lane.values(), default=0),
    )


def slots_of(panels: Sequence[Panel]) -> list[str]:
    """Step ids in step order over all panels.

    A step that only a later panel has sits after its predecessor, or last.
    """
    slots = [s.id for s in panels[0].plan.steps]
    for panel in panels[1:]:
        prev: str | None = None
        for step in panel.plan.steps:
            sid = panel.slot.get(step.id, step.id)
            if sid not in slots:
                slots.insert(len(slots) if prev is None else slots.index(prev) + 1, sid)
            prev = sid
    return slots


def match_steps(reference: PlanDocument, other: PlanDocument) -> dict[str, str]:
    """Step id of ``other`` to the id of the reference step it matches.

    A step matches by id first, then by its number and verb, then, in plans of one tool, by
    its verb in run order between the steps already matched. A step with no match is
    left out: it is new in ``other``.
    """
    ids = {s.id for s in reference.steps}
    slot = {s.id: s.id for s in other.steps if s.id in ids}
    free = {(s.number, s.op): s.id for s in reference.steps if s.id not in slot.values()}
    for step in other.steps:
        if step.id in slot:
            continue
        mate = free.get((step.number, step.op))
        if mate is not None and mate not in slot.values():
            slot[step.id] = mate
    if reference.tool.name != other.tool.name:  # two tools share no recipe to align
        return slot
    return _align_in_order(reference, other, slot)


def _align_in_order(
    reference: PlanDocument, other: PlanDocument, slot: dict[str, str]
) -> dict[str, str]:
    """Match the steps still free by verb, in run order, between the steps already matched.

    Two recipes that run the same kind of step under two ids, such as ``apply`` and
    ``apply_intensive``, still share a slot. A match never crosses one made before, so the
    slots keep the order of the run in every panel.
    """
    ref_pos = {s.id: i for i, s in enumerate(reference.steps)}
    taken = set(slot.values())
    floor = -1  # the reference position of the last match
    ceiling = {}  # for each unmatched step: the position of the next anchor
    anchor = len(reference.steps)
    for step in reversed(other.steps):
        if step.id in slot:
            anchor = ref_pos[slot[step.id]]
        ceiling[step.id] = anchor
    for step in other.steps:
        if step.id in slot:
            floor = ref_pos[slot[step.id]]
            continue
        for ref in reference.steps[floor + 1 : ceiling[step.id]]:
            if ref.id not in taken and ref.op == step.op:
                slot[step.id] = ref.id
                taken.add(ref.id)
                floor = ref_pos[ref.id]
                break
    return slot


def _config_values(plan: PlanDocument) -> dict[str, str]:
    from okasa.provenance.diff import _config_values as values

    return {key: value for key, (value, _) in values(plan).items()}


def _names(sources: Sequence[str], names: Sequence[str] | None) -> list[str]:
    if names:
        if len(names) != len(sources):
            raise ValueError(f"--names gives {len(names)} names for {len(sources)} inputs")
        return list(names)
    stems = [
        Path(s).name.rsplit(".", 1)[0] if "." in Path(s).name else Path(s).name for s in sources
    ]
    if len(set(stems)) < len(stems):  # the same file name in two folders: add the folder
        stems = [
            f"{Path(s).resolve().parent.name}/{stem}"
            for s, stem in zip(sources, stems, strict=True)
        ]
    return stems


def build_panels(
    sources: Sequence[str | Path | PlanDocument],
    *,
    adapter: str | None = None,
    names: Sequence[str] | None = None,
    inspect: bool = False,
    private: bool = False,
) -> list[Panel]:
    """Read every input as a plan and compare each with the first.

    Raises
    ------
    ValueError
        With fewer than two inputs, when an input holds no plan, or on a wrong number of names.
    """
    from okasa.provenance.diff import read_side

    if len(sources) < 2:
        raise ValueError("small multiples need at least two inputs")
    labels = [
        s.config.path if isinstance(s, PlanDocument) else found_path(s, Path.cwd()) for s in sources
    ]
    shown = _names(labels, names)
    panels = [
        Panel(name, read_side(s, adapter=adapter, inspect=inspect, private=private), label)
        for s, name, label in zip(sources, shown, labels, strict=True)
    ]
    first = panels[0]
    first.slot = {s.id: s.id for s in first.plan.steps}
    for panel in panels[1:]:
        panel.diff = diff_plans(first.plan, panel.plan, labels=(first.name, panel.name))
        panel.slot = match_steps(first.plan, panel.plan)
        panel.matched = bool(panel.slot)
    for panel in panels:
        panel.values = _config_values(panel.plan)
    return panels


_PATH_WORDS = ("path", "dir", "root", "stem", "filename", "library", "expect", "file", "folder")


def _file_key(key: str, panels: Sequence[Panel]) -> bool:
    """Whether a config key names a file or a tree expectation rather than a value."""
    low = key.lower()
    if any(word in low for word in _PATH_WORDS):
        return True
    values = [p.values.get(key, "") for p in panels]
    return any("/" in v or v.endswith((".zarr", ".nc", ".csv", ".toml", ".yaml")) for v in values)


def differing_keys(panels: Sequence[Panel]) -> list[str]:
    """Config keys that differ from the first panel, those that differ in most panels first.

    Equal counts keep the keys of value semantics before the keys that only name files
    or tree expectations, then the order in which the keys were met.
    """
    first = panels[0].values
    counts: dict[str, int] = {}
    for panel in panels[1:]:
        for key in [*panel.values, *(k for k in first if k not in panel.values)]:
            if first.get(key) != panel.values.get(key):
                counts[key] = counts.get(key, 0) + 1
    order = {key: i for i, key in enumerate(counts)}
    return sorted(counts, key=lambda k: (-counts[k], _file_key(k, panels), order[k]))


# ---------------------------------------------------------------- the size line


def _made_dim(step: Step, output: Output) -> str | None:
    for t in step.transform:
        if t.kind == "contract-into" and t.into:
            return t.into
    for kind in ("introduce", "select"):
        for t in step.transform:
            if t.kind == kind:
                return t.dim
    return output.dims[0].name if output.dims else None


def size_text(panel: Panel, step: Step, sizes: str) -> str:
    """The number under a box: the size and index letter of the dimension the step makes."""
    out = step.outputs[0] if step.outputs else None
    if out is None:
        return "?"
    if sizes == "bytes":
        return human_bytes(out.bytes)
    name = _made_dim(step, out)
    if name is None:
        return "?"
    symbol = _symbols(panel.plan).get(name, name)
    dim = next((d for d in out.dims if d.name == name), None)
    if dim is not None and dim.ragged_over:
        return f"{dim.size_text} {symbol}"
    size = dim.size if dim is not None else None
    return f"{'?' if size is None else format(size, ',')} {symbol}"


def _same_output(a: Step, b: Step) -> list[str]:
    """Kinds of change between two steps matched by number and verb."""
    if not a.outputs or not b.outputs:
        return []
    x, y = a.outputs[0], b.outputs[0]
    kinds: list[str] = []
    if [d.name for d in x.dims] != [d.name for d in y.dims] or [d.size for d in x.dims] != [
        d.size for d in y.dims
    ]:
        kinds.append("shape")
    if x.bytes != y.bytes:
        kinds.append("size")
    return kinds


def _marks(panel: Panel, reference: Panel | None = None) -> tuple[dict[str, list[str]], set[str]]:
    """Slot to the kinds of its changes against the first panel, and the slots new here.

    A panel no step of which matches the reference marks nothing.
    """
    kinds: dict[str, list[str]] = {}
    new: set[str] = set()
    if panel.diff is None or not panel.matched:
        return kinds, new
    by_id = {s.id: s for s in panel.plan.steps}
    unmatched = {sid for sid in by_id if sid not in panel.slot}
    new.update(unmatched)
    new = {panel.slot.get(sid, sid) for sid in new}
    for change in panel.diff.changes:
        if change.kind == "step" and not change.a:
            continue
        for step in change.steps:
            if step in by_id and step in panel.slot:
                slot = panel.slot[step]
                if change.kind not in kinds.setdefault(slot, []):
                    kinds[slot].append(change.kind)
    if reference is not None:  # steps matched by number and verb are not in the diff
        ref_steps = {s.id: s for s in reference.plan.steps}
        for sid, slot in panel.slot.items():
            if sid != slot:
                for kind in _same_output(ref_steps[slot], by_id[sid]):
                    if kind not in kinds.setdefault(slot, []):
                        kinds[slot].append(kind)
    return {k: v for k, v in kinds.items() if v}, new


def _kinds(
    panel: Panel, marks: tuple[dict[str, list[str]], set[str]], slot: str
) -> list[str] | None:
    """The kinds printed after ``Δ`` under a box, or ``None`` for an unmarked step."""
    if panel.diff is None or not panel.matched:
        return None
    kinds, new = marks
    if slot in new:
        return ["new"]
    return kinds.get(slot)


def _size_lines(kinds: Sequence[str] | None, size: str, room: float) -> list[str]:
    """``Δ <kinds> · <size>`` on one line. When it does not fit under its box, the kinds
    wrap, and the size takes the last line."""
    if not kinds:
        return [size]
    one = f"Δ {', '.join(kinds)} · {size}"
    if text_width(one, _CAPTION, "mono") <= room:
        return [one]
    lines: list[str] = []
    current = "Δ"
    for i, kind in enumerate(kinds):
        word = kind + ("," if i < len(kinds) - 1 else "")
        trial = f"{current} {word}"
        if current != "Δ" and text_width(trial, _CAPTION, "mono") > room:
            lines.append(current)
            current = word
        else:
            current = trial
    lines.append(current)
    return [*lines, size]


def verb_of(step: Step) -> str:
    """The word printed in a box. A join or a statistic that has its own id says it.

    ``stack``, ``attach_share`` and ``weight_share`` are three different steps. None of them
    is a ``[[join]]`` of the config, so the word ``join`` is never printed for them.
    """
    if step.op in ("join", "statistic") and step.id != step.op:
        return step.id.split("_")[0] if step.op == "join" else step.id.split("_")[-1]
    return step.op


def _gap_steps(panel: Panel) -> set[str]:
    """Ids of the steps a gap of the plan touches."""
    return {g.step for g in panel.plan.gaps if g.step}


def _extras(panel: Panel, step: Step) -> list[str]:
    """Marks printed under a box before its size: outside the tool, and a gap."""
    out: list[str] = []
    title = next((g.title for g in panel.plan.groups if g.number == step.group), "")
    if title.casefold() == "before the tool":
        out.append("before the tool")
    if step.id in _gap_steps(panel):
        out.append("INCOMPLETE")
    return out


def _gap_line(panel: Panel) -> str | None:
    """The line under the name of a panel whose plan has gaps."""
    n = len(panel.plan.gaps)
    if not n:
        return None
    return f"INCOMPLETE · {n} gap{'s' if n != 1 else ''}"


# ---------------------------------------------------------------- layout


def _plan_layout(
    panels: Sequence[Panel], sizes: str, width: float | None, margin: float, gap: float
) -> Layout:
    verbs = [verb_of(s) for p in panels for s in p.plan.steps] + [
        s.number for p in panels for s in p.plan.steps
    ]
    base = max(_MIN_BOX, max(text_width(v, _BODY) for v in verbs) + 16.0)
    keys = differing_keys(panels)
    key_lines = (min(len(keys), _MAX_KEYS) + (1 if len(keys) > _MAX_KEYS else 0)) if keys else 0
    marked = [
        (panel, _marks(panel, panels[0]), sid, step)
        for panel in panels
        for sid, step in panel.steps.items()
    ]

    def lines_of(room: float) -> list[int]:
        return [
            len(_size_lines(_kinds(panel, m, sid), size_text(panel, step, sizes), room))
            + len(_extras(panel, step))
            for panel, m, sid, step in marked
        ]

    # widen the shared box rather than wrap a long Δ line, up to 1.6 times the verb width
    longest = max(
        (
            text_width(
                _size_lines(_kinds(p, m, sid), size_text(p, st, sizes), 1e6)[0], _CAPTION, "mono"
            )
            for p, m, sid, st in marked
        ),
        default=0.0,
    )
    box_w = max(base, min(longest - _ARROW + 4.0, 1.6 * base))
    room = box_w + _ARROW - 8
    lines = max([1, *lines_of(room)])
    grids = tuple(grid_of(p) for p in panels)
    cols = max(g.cols for g in grids)
    strip = cols * box_w + (cols - 1) * _ARROW
    count = len(panels)
    if width is None:  # room for two panels in a row, at most 1600 px
        width = min(min(count, 2) * strip + (min(count, 2) - 1) * gap + 2 * margin, _MAX_AUTO)
    panel_w = strip
    columns = max(1, min(count, int((width - 2 * margin + gap) // (panel_w + gap))))
    columns = math.ceil(count / math.ceil(count / columns))  # balance the rows
    unmatched = int(any(not p.matched for p in panels[1:]))
    gaps = int(any(p.plan.gaps for p in panels))
    return Layout(
        box_w,
        cols,
        panel_w,
        columns,
        lines,
        key_lines,
        unmatched,
        gaps,
        int(any(_absent(p, panels[0], i) for i, p in enumerate(panels))),
        max(g.lanes for g in grids),
        grids,
    )


def _value_text(value: str, room: float) -> str:
    if text_width(value, _CAPTION, "mono") <= room:
        return value
    cut = value
    while cut and text_width(cut + "…", _CAPTION, "mono") > room:
        cut = cut[:-1]
    return cut + "…"


def _draw_panel(
    canvas: Canvas,
    theme: Theme,
    panel: Panel,
    index: int,
    x: float,
    y: float,
    lay: Layout,
    first: Panel,
    keys: Sequence[str],
    sizes: str,
    letter: str | None,
) -> float:
    """Draw one panel at (x, y). Return its height."""
    c = theme.colors
    s = theme.strokes
    g = canvas.group(role="panel", id=f"panel-{index}", data={"panel": panel.name})
    top = y
    heading = [Span(panel.name, fill=c.ink, weight=600)]
    if index == 0:
        heading.append(Span("  reference", fill=c.muted, weight=400))
    tx = x
    if letter:
        g.text(x, y + 13, letter, size=_HEADING, fill=c.ink, weight=600)
        tx = x + 16
    g.text(tx, y + 13, heading, size=_HEADING, fill=c.ink)
    y += 13
    if lay.gap_lines:
        y += _LINE
        line = _gap_line(panel)
        if line:
            g.text(x, y, line, size=_CAPTION, fill=c.ink, weight=700, family="mono")
    shown = list(keys[:_MAX_KEYS])
    for key in shown:
        y += _LINE + (4 if key is shown[0] else 0)
        value = panel.values.get(key)
        line = f"{compact_key(key)} ·" if value is None else f"{compact_key(key)} = {value}"
        g.text(x, y, _value_text(line, lay.panel_w), size=_CAPTION, fill=c.ink, family="mono")
    if len(keys) > _MAX_KEYS:
        y += _LINE
        g.text(x, y, f"+{len(keys) - _MAX_KEYS} keys", size=_CAPTION, fill=c.muted, family="mono")
    y += 14
    marks = _marks(panel, first)
    if lay.note_lines:
        y += _LINE
        if index > 0 and not panel.matched:
            g.text(x, y - 4, NO_MATCH, size=_CAPTION, fill=c.ink, family="mono")
    row_h = _BOX_H + _SIZE_BASE + _LINE * (lay.size_lines - 1) + 14
    grid = lay.grids[index]
    for step in panel.plan.steps:
        sid = panel.slot.get(step.id, step.id)
        col, row = grid.cell[step.id]
        bx = x + col * (lay.box_w + _ARROW)
        by = y + row * row_h
        marked = _kinds(panel, marks, sid) if index > 0 else None
        full = marked is not None
        plain = index > 0 and not panel.matched
        ink = c.ink if (full or plain) else c.muted
        cell = g.group(
            role="node",
            node=f"{index}:{sid}",
            data={"panel": panel.name, "step": sid, "changed": "yes" if full else "no"},
        )
        cell.rect(
            bx,
            by,
            lay.box_w,
            _BOX_H,
            fill=c.card,
            stroke=c.ink if full else (c.edge if not plain else c.ink),
            sw=s.op if full else s.hair,
            rx=theme.radius.card,
        )
        cell.text(bx + lay.box_w / 2, by + 17, step.number, size=_BODY, fill=ink, anchor="middle")
        cell.text(bx + lay.box_w / 2, by + 33, verb_of(step), size=_BODY, fill=ink, anchor="middle")
        lines = [
            *_extras(panel, step),
            *_size_lines(marked, size_text(panel, step, sizes), lay.box_w + _ARROW - 8),
        ]
        for k, line in enumerate(lines):
            cell.text(
                bx + lay.box_w / 2,
                by + _BOX_H + _SIZE_BASE + k * _LINE,
                line,
                size=_CAPTION,
                fill=ink,
                family="mono",
                anchor="middle",
            )
    _draw_edges(g, theme, panel, grid, lay, x, y, row_h)
    bottom = y + lay.lanes * row_h - 14
    gone = _absent(panel, first, index)
    if lay.extra_lines:
        bottom += 14
        if gone:
            cell = g.group(role="absent", data={"panel": panel.name})
            cell.text(x, bottom, gone, size=_CAPTION, fill=c.ink, family="mono")
    return bottom - top + 14


def _absent(panel: Panel, first: Panel, index: int) -> str:
    """``Δ absent`` and the numbers of the steps of the first panel that this panel lacks."""
    if index == 0 or not panel.matched:
        return ""
    here = {panel.slot.get(st.id, st.id) for st in panel.plan.steps}
    gone = [f"{st.number} {verb_of(st)}" for st in first.plan.steps if st.id not in here]
    return ("Δ absent · " + ", ".join(gone)) if gone else ""


def _draw_edges(
    g: Canvas,
    theme: Theme,
    panel: Panel,
    grid: Grid,
    lay: Layout,
    x: float,
    y: float,
    row_h: float,
) -> None:
    """One arrow per data edge of the plan. A step that reads two arrays has two arrows into
    it. A step that two steps read has one start and a fork. No other arrow is drawn."""
    c, s = theme.colors, theme.strokes
    cell = grid.cell
    slot = panel.slot
    for a, b in grid.edges:
        (ca, la), (cb, lb) = cell[a], cell[b]
        ins = sorted((p for p, q in grid.edges if q == b), key=lambda p: (cell[p][1], cell[p][0]))
        above = [p for p in ins if cell[p][1] < lb]
        below = [p for p in ins if cell[p][1] > lb]
        if la == lb:
            shift = 0.0
        elif la < lb:
            shift = -8.0 * (len(above) - above.index(a))
        else:
            shift = 8.0 * (below.index(a) + 1)
        x1 = x + ca * (lay.box_w + _ARROW) + lay.box_w
        x2 = x + cb * (lay.box_w + _ARROW)
        y1 = y + la * row_h + _BOX_H / 2
        y2 = y + lb * row_h + _BOX_H / 2 + shift
        edge = g.group(role="edge", data={"from": slot.get(a, a), "to": slot.get(b, b)})
        if abs(y1 - y2) < 0.5:
            edge.arrow(x1 + 1, y1, x2 - 1, y2, stroke=c.edge, sw=s.edge, head=5)
            continue
        xm = x1 + _ARROW / 2
        edge.line(x1 + 1, y1, xm, y1, stroke=c.edge, sw=s.edge)
        edge.line(xm, y1, xm, y2, stroke=c.edge, sw=s.edge)
        edge.arrow(xm, y2, x2 - 1, y2, stroke=c.edge, sw=s.edge, head=5)


def footer_lines(
    panels: Sequence[Panel], keys: Sequence[str], sizes: str, synthetic: bool
) -> list[str]:
    """The three lines under the grid, and the keys that did not fit a header."""
    under = (
        "Under each step: the bytes of its output."
        if sizes == "bytes"
        else "Under each step: the size of the dimension it makes."
    )
    files = [Path(p.source).name for p in panels]
    if len(set(files)) < len(files):  # the same file name in two folders: add the folder
        files = [
            f"{Path(p.source).resolve().parent.name}/{f}"
            for p, f in zip(panels, files, strict=True)
        ]
    plans = ", ".join(files)
    lines = [
        MULTIPLES_KEY,
        "Arrows are the data edges of each plan, not the order of the run. "
        f"Same box size in every panel. {under}",
        f"Schematic. Box size carries no size. Plans: {plans}."
        + (" Synthetic data." if synthetic else ""),
    ]
    if any(p.plan.gaps for p in panels):
        lines.insert(
            1,
            "INCOMPLETE: the plan of that panel has a gap. A step a gap touches is marked, "
            "and so is each step made before the tool.",
        )
    if len(keys) > _MAX_KEYS:
        lines.insert(
            3 if any(p.plan.gaps for p in panels) else 2,
            "Keys that differ: " + ", ".join(compact_key(k) for k in keys) + ".",
        )
    return lines


def draw_multiples(
    panels: Sequence[Panel],
    theme: Theme,
    *,
    sizes: str = "dims",
    width: float | None = None,
    margin: float = _MARGIN,
    gap: float = _GAP,
    lettered: bool = False,
    synthetic: bool = False,
) -> Scene:
    """Draw the grid of panels, the keys and the notice.

    Parameters
    ----------
    width
        Figure width in px. ``None`` makes room for two panels in a row.
    margin, gap
        Figure margin and the gap between panels, in px.
    lettered
        Put a letter a, b, c before each name (a journal preset).
    """
    if sizes not in ("dims", "bytes"):
        raise ValueError(f"--sizes is dims or bytes, not {sizes!r}")
    c = theme.colors
    lay = _plan_layout(panels, sizes, width, margin, gap)
    keys = differing_keys(panels)
    scene = Scene(theme=theme, title="Small multiples of " + ", ".join(p.name for p in panels))
    scene.desc = "One step strip per input, compared with the first."
    rows = math.ceil(len(panels) / lay.columns)
    head_h = 13 + (4 + _LINE * min(len(keys), _MAX_KEYS) if keys else 0)
    head_h += _LINE if len(keys) > _MAX_KEYS else 0
    head_h += _LINE * lay.note_lines + _LINE * lay.gap_lines
    strip_rows = lay.lanes
    row_h = _BOX_H + _SIZE_BASE + _LINE * (lay.size_lines - 1) + 14
    panel_h = head_h + 14 + strip_rows * row_h + 14 * lay.extra_lines
    grid = scene.group(role="grid")
    for i, panel in enumerate(panels):
        r, col = divmod(i, lay.columns)
        _draw_panel(
            grid,
            theme,
            panel,
            i,
            margin + col * (lay.panel_w + gap),
            margin + r * (panel_h + gap),
            lay,
            panels[0],
            keys,
            sizes,
            "abcdefghijklmnopqrstuvwxyz"[i] if lettered else None,
        )
    total_w = margin * 2 + lay.columns * lay.panel_w + (lay.columns - 1) * gap
    wrap_w = max(width or total_w, total_w) - 2 * margin
    y = margin + rows * panel_h + (rows - 1) * gap + 8
    foot = scene.group(role="footer")
    for k, line in enumerate(footer_lines(panels, keys, sizes, synthetic)):
        for text in wrap(line, wrap_w, _CAPTION):
            y += _LINE
            foot.text(margin, y, text, size=_CAPTION, fill=c.ink if k == 0 else c.muted)
    scene.fit(margin=margin)
    scene.meta.update({"layout": "multiples", "panels": len(panels)})
    return scene


def _pair(key: str, value: str | None) -> str:
    return f"{compact_key(key)} ·" if value is None else f"{compact_key(key)} = {value}"


def panel_lines(panels: Sequence[Panel], keys: Sequence[str]) -> list[str]:
    """One line per panel for the legend file of a preset."""
    out: list[str] = []
    for i, p in enumerate(panels):
        diffs = "; ".join(f"{_pair(k, p.values.get(k))}" for k in keys)
        tail = "reference" if i == 0 else (diffs or "same config keys as the first")
        out.append(f"{'abcdefghijklmnopqrstuvwxyz'[i]}, {p.name}: {tail}.")
    return out


def synthetic_inputs(sources: Sequence[Any]) -> bool:
    """Whether an input is labelled synthetic by its file name."""
    return any("synthetic" in str(s).lower() for s in sources)


def input_names(panels: Sequence[Panel]) -> Mapping[str, str]:
    """Panel name to the input it came from."""
    return {p.name: p.source for p in panels}
