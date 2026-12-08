"""The patent drawing of a plan: ``mission`` with ``placement: spine`` in the patent family.

Steps sit on the grid of ``okasa.scene.dimflow``.
Marks and the description list come from ``okasa.scene.patent``. The module reads the
model and its plan. It imports no layout.

Geometry is computed along two axes. ``a`` is the flow axis and ``b`` the cross axis.
A wide figure puts ``a`` on x. When the figure would be too wide it puts ``a`` on y, so
the grid runs top to bottom and side items sit to the right.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from okasa.provenance import plan_for
from okasa.provenance.model import Output, PlanDocument, Step
from okasa.provenance.tex import tex_text
from okasa.scene import dimflow, patent
from okasa.scene.badges import _lines as badge_lines
from okasa.scene.badges import badge_band, badge_rows
from okasa.scene.notation import (
    Line,
    Piece,
    flow,
    math_piece,
    symbol_piece,
    text_piece,
    words_and_math,
)
from okasa.scene.parts import SIZE, plan_sentence, tall_notice, title_block
from okasa.scene.planparts import index_entries, index_key, stated_roles
from okasa.scene.primitives import Box, Scene
from okasa.scene.text import measured_as, text_width, wrap
from okasa.semantics.model import SemanticModel
from okasa.themes import Theme

__all__ = ["STYLE_SENTENCE", "build"]

MARGIN = 32.0
MAX_WIDTH = 1600.0
GAP_A = 72.0
GAP_B = 56.0
#: Gaps that hold a leader band (44 px) and routing lanes: columns when the grid runs
#: top to bottom, rows where a channel runs, and the stack of an alternative set.
GAP_A_LEAD = 104.0
GAP_B_LEAD = 96.0
CHANNEL_AT = 28.0
GATE_EXTRA = 36.0
STACK_GAP = 40.0
STACK_GAP_LEAD = 52.0
SLOT = 12.0
LANE = 5.0
BUMPS = (14.0, -14.0, 22.0, -22.0)  # tries to move a last approach off a foreign trunk
TRUNK_TOL = 6.0  # px of shared run that the eye does not read as a join
GATE_APPROACH = 16.0
HEAD_APART = 9.0  # px between two arrowheads into one box
BOX_MIN = 120.0
BOX_MAX = 200.0
BOX_PAD = 24.0
LEADER_ROOM = 44.0
STYLE_SENTENCE = "Box size and position carry no size."
#: The words of the key, by mark. Only the marks that appear are named.
KEY_WORDS = {
    "box": "Box: a step.",
    "cyl": "Cylinder: a file on disk.",
    "or": "OR: one of the alternatives.",
    "ext": "EXTERNAL: made outside the plan.",
}
KEY_TAIL = "Numerals are explained in the list."
NOTES_SENTENCE = "The notes of each step are in the plan. okasa show prints them."
#: The least width of a list beside the drawing, and the space between them.
BESIDE_MIN = 480.0
BESIDE_GAP = 48.0
BESIDE_MAX = 720.0
#: Room kept at the right edge, since a line measured by the renderer may run a few px long.
BESIDE_SLACK = 16.0
#: Text of the list and the notes is measured as the serif it is drawn in.
TEXT_FAMILY = {"math": "times"}
CHANGE_MARKS = (
    ("−", "− removed"),
    ("↓", "↓ reduced to length 1"),
    ("+", "+ introduced"),
    ("⊂", "⊂ subset of labels"),
    ("?", "? change not stated"),
)


@dataclass
class Item:
    """One mark of the drawing: a box, a cylinder, a folded group or an external input."""

    key: str
    kind: str  # box, cyl, fold, ext, written
    group: int
    steps: list[Step] = field(default_factory=list)
    output: Output | None = None
    col: int = 0
    row: int = 0
    lines: list[str | Line] = field(default_factory=list)
    numeral: str = ""
    alt: dimflow.AlternativeSet | None = None
    source: str = ""  # a written item: the key of its step
    w: float = BOX_MIN
    h: float = 52.0
    bd: float = 0.0  # height of the run-record badge under the card
    # abstract geometry: card extents on the flow axis a and the cross axis b
    a0: float = 0.0
    b0: float = 0.0
    ea: float = 0.0
    eb: float = 0.0
    bd_a: float = 0.0
    bd_b: float = 0.0
    note: str = ""
    raw: list[str | Line] = field(default_factory=list)  # the label before wrapping

    @property
    def cell(self) -> tuple[int, int]:
        return self.col, self.row


@dataclass
class Gate:
    """An OR gate after an alternative set."""

    key: str
    col: int
    row: int
    members: list[Item]
    a: float = 0.0
    b: float = 0.0


@dataclass
class Edge:
    src: str  # item or gate key
    dst: str
    points: list[tuple[float, float]] = field(default_factory=list)


_CAMEL = re.compile(r"[a-z][A-Z]")
_IDENT = re.compile(r"[_./\d]|[a-z][A-Z]")


def _runs(e: Edge) -> list[tuple[tuple[tuple[float, float], tuple[float, float]], bool]]:
    """The straight runs of a wire, each with whether it is the one into the arrowhead."""
    n = len(e.points) - 1
    return [((e.points[k], e.points[k + 1]), k == n - 1) for k in range(n)]


def _heads_close(a: Edge, b: Edge) -> bool:
    """Whether the arrowheads of two wires into one box sit under ``HEAD_APART`` apart."""
    p, q = a.points[-1], b.points[-1]
    for axis in (0, 1):
        if abs(p[axis] - q[axis]) < 0.5 and abs(p[1 - axis] - q[1 - axis]) < HEAD_APART:
            return True
    return False


def _overlap(
    s: tuple[tuple[float, float], tuple[float, float]],
    t: tuple[tuple[float, float], tuple[float, float]],
) -> float:
    """Length shared by two axis-parallel runs on one line, else 0."""
    for axis in (0, 1):
        other = 1 - axis
        if (
            abs(s[0][other] - s[1][other]) < 0.5
            and abs(t[0][other] - t[1][other]) < 0.5
            and abs(s[0][other] - t[0][other]) < 0.5
        ):
            lo = max(min(s[0][axis], s[1][axis]), min(t[0][axis], t[1][axis]))
            hi = min(max(s[0][axis], s[1][axis]), max(t[0][axis], t[1][axis]))
            return max(0.0, hi - lo)
    return 0.0


def _caps(title: str) -> str:
    """The box label: capitals, but a CamelCase name keeps its case."""
    words = title.split(" · ")[0].strip().split(" ")
    return " ".join(w if _CAMEL.search(w) else patent.capitalise(w) for w in words)


def _is_identifier(text: str) -> bool:
    """True when the first token is a name: ``_``, ``.``, ``/``, a digit or CamelCase."""
    token = text.split(" ", 1)[0].strip("(),:;")
    return len(token) == 1 or bool(_IDENT.search(token))


def _sentence(text: str, *, caveat: bool = False) -> str:
    """A proper sentence: a capital first, a full stop last.

    A name keeps its case. A caveat that starts with a name takes the prefix ``Caveat:``.
    """
    text = text.strip()
    if not text:
        return text
    if _is_identifier(text):
        text = f"Caveat: {text}" if caveat else text
    elif text[0].isalpha() and text[0].islower():
        text = text[0].upper() + text[1:]
    return text if text.endswith((".", "?", "!")) else text + "."


class _Sheet:
    def __init__(
        self,
        model: SemanticModel,
        plan: PlanDocument,
        theme: Theme,
        detail: str,
        width: float | None,
    ) -> None:
        self.model = model
        self.plan = plan
        self.theme = theme
        self.detail = detail
        self.full = detail == "full"
        self.want = width
        self.records = badge_rows(getattr(model, "plan", None) or plan)
        self.pl = dimflow.place(plan)
        self.prod = dimflow.producers(plan)
        self.items: list[Item] = []
        self.by_key: dict[str, Item] = {}
        self.owner: dict[str, str] = {}  # step id -> item key
        self.gates: dict[str, Gate] = {}
        self.edges: list[Edge] = []
        self._bump: dict[tuple[str, str], float] = {}
        self.leaders: list[patent.Leader] = []
        self.touching: list[tuple[str, int]] = []
        self._list_items: dict[int, list[Item]] = {}
        self.transposed = False
        self.left_out = False
        self.wide: set[int] = set()  # rows whose gap below holds a routing channel
        self.used_gaps: set[int] = set()
        self.box_w = BOX_MIN
        self.col_start: dict[int, float] = {}
        self.col_ext: dict[int, float] = {}
        self.row_center: dict[int, float] = {}
        self.row_start: dict[int, float] = {}
        self.row_end: dict[int, float] = {}
        self.gutter: dict[int, float] = {}
        self.channel: dict[int, float] = {}
        self.scene = Scene(theme=theme, title=model.title)

    # ------------------------------------------------------------ items

    def _fold_info(self) -> dict[str, tuple[Any, dict[str, Any]]]:
        out: dict[str, tuple[Any, dict[str, Any]]] = {}
        for node in self.model.nodes:
            meta = node.spec.meta if isinstance(node.spec.meta, dict) else {}
            info = meta.get("folded")
            if isinstance(info, dict):
                out[node.id] = (node, info)
        return out

    def _make_items(self) -> None:
        plan, pl = self.plan, self.pl
        folds = self._fold_info()
        member_of = {str(m): fid for fid, (_, i) in folds.items() for m in i.get("members", [])}
        spine_ids = {st.id for st in pl.spine}
        made: dict[str, Item] = {}
        on_spine: set[str] = set()  # folds already set in the cell of a spine member
        for step in plan.steps:
            fid = member_of.get(step.id)
            if fid is not None:
                if fid not in made:
                    made[fid] = self._fold_item(fid, *folds[fid])
                    self._add(made[fid])
                made[fid].steps.append(step)
                self.owner[step.id] = fid
                col, row = pl.at(step)
                first = made[fid]
                if step.id in spine_ids and fid not in on_spine:
                    first.col, first.row = col, row  # the fold stands in its spine member's column
                    on_spine.add(fid)
                elif fid not in on_spine:
                    if len(first.steps) == 1:
                        first.col, first.row = col, row
                    first.col = min(first.col, col)
                continue
            item = self._step_item(step)
            self._add(item)
            self.owner[step.id] = item.key
            if step.op != "load":
                for out in step.outputs:
                    if out.file:
                        self._add(self._written(step, out, item))
        for out in pl.external:
            self._add(
                Item(
                    key=f"ext:{out.name}",
                    kind="ext",
                    group=self._reader_group(out.name),
                    output=out,
                    lines=["EXTERNAL", out.name],
                )
            )
        self.by_key = {i.key: i for i in self.items}

    def _add(self, item: Item) -> None:
        self.items.append(item)
        self.by_key[item.key] = item

    def _reader_group(self, name: str) -> int:
        for s in self.plan.steps:
            if name in s.inputs:
                return s.group
        return 0

    def _step_item(self, step: Step) -> Item:
        col, row = self.pl.at(step)
        out = step.outputs[0] if step.outputs else None
        cyl = step.op == "load" and out is not None and bool(out.file)
        return Item(
            key=step.id,
            kind="cyl" if cyl else "box",
            group=step.group,
            steps=[step],
            output=out,
            col=col,
            row=row,
            lines=[_caps(step.title)],
            alt=self.pl.alt_of(step),
        )

    def _written(self, step: Step, out: Output, item: Item) -> Item:
        read = any(out.name in s.inputs for s in self.plan.steps)
        label = Line((self._array_piece(out),))
        return Item(
            key=f"out:{step.id}:{out.name}",
            kind="written",
            group=step.group,
            steps=[step],
            output=out,
            col=item.col + 1,
            row=item.row,
            lines=["STORED" if read else "OUTPUT", label],
            source=item.key,
        )

    def _fold_item(self, fid: str, node: Any, info: dict[str, Any]) -> Item:
        group = str(info.get("group") or "0.0")
        number = group.split(".")[0]
        count = int(info.get("steps") or 0)
        return Item(
            key=fid,
            kind="fold",
            group=int(number) if number.isdigit() else 0,
            lines=[patent.capitalise(str(info.get("title") or node.label)), f"{count} STEPS"],
            note=str(info.get("title") or node.label),
        )

    @staticmethod
    def _array_piece(out: Output) -> Piece:
        label, is_symbol = dimflow.array_label(out)
        if is_symbol:
            piece = symbol_piece(label, 14.0) or _tex_fallback(label)
            return piece
        return text_piece(label, 12.0, family="math")

    # ------------------------------------------------------------ grid

    def _cells(self) -> dict[tuple[int, int], list[Item]]:
        cells: dict[tuple[int, int], list[Item]] = {}
        for it in self.items:
            cells.setdefault(it.cell, []).append(it)
        return cells

    def _readers(self, name: str) -> list[Item]:
        """Items that read the array ``name``, an alternative set counted once."""
        seen: dict[str, Item] = {}
        for s in self.plan.steps:
            if name in s.inputs and self.owner.get(s.id) in self.by_key:
                it = self.by_key[self.owner[s.id]]
                seen.setdefault(it.key, it)
        return list(seen.values())

    def _move_sources(self) -> None:
        """A load or external input with one reader sits in its column, on the first free row."""
        movers: list[tuple[Item, Item]] = []
        spine_ids = {st.id for st in self.pl.spine}
        for it in self.items:
            if it.steps and it.steps[0].id in spine_ids:
                continue  # a spine source keeps its column and row
            if self._is_source(it):
                names = [it.output.name] if it.output else []
                readers = {r.key: r for n in names for r in self._readers(n)}
                units = {(r.alt.members[0].id if r.alt else r.key): r for r in readers.values()}
                if len(units) == 1:
                    movers.append((it, next(iter(units.values()))))
        moving = {m.key for m, _ in movers}
        for it, reader in movers:
            it.col, it.row = reader.col, 10_000 + len(moving)  # off the grid while others settle
        occupied = {i.cell for i in self.items if i.key not in moving and i.kind != "written"}
        for it, reader in movers:
            for offset in _offsets():
                cell = (reader.col, reader.row + offset)
                if cell not in occupied:
                    it.col, it.row = cell
                    occupied.add(cell)
                    break
        # a source never sits right of a reader: a fold can bring a reader to an earlier column
        taken = {i.cell for i in self.items if i.kind != "written"}
        for it in self.items:
            if it.key in moving or it.output is None or not self._is_source(it):
                continue
            if it.steps and it.steps[0].id in spine_ids:
                continue
            later = self._readers(it.output.name)
            if later and it.col > min(r.col for r in later):
                col = min(r.col for r in later)
                for offset in _offsets(zero=True):
                    cell = (col, it.row + offset)
                    if cell not in taken:
                        taken.discard(it.cell)
                        it.col, it.row = cell
                        taken.add(cell)
                        break
        occupied = {i.cell for i in self.items if i.kind != "written"}
        # written outputs sit right of their step on a free row
        for it in self.items:
            if it.kind != "written":
                continue
            src = self.by_key[it.source]
            for offset in _offsets(zero=True):
                cell = (src.col + 1, src.row + offset)
                if cell not in occupied:
                    it.col, it.row = cell
                    occupied.add(cell)
                    break

    @staticmethod
    def _is_source(it: Item) -> bool:
        return it.kind in ("cyl", "ext") or (it.kind == "box" and it.steps[0].op == "load")

    def _compress(self) -> None:
        cols = sorted({i.col for i in self.items})
        rows = sorted({i.row for i in self.items})
        for it in self.items:
            it.col = cols.index(it.col)
            it.row = rows.index(it.row)

    # ------------------------------------------------------------ numbering

    def _number(self) -> list[patent.ListGroup]:
        order: list[Item] = []
        for step in self.plan.steps:
            key = self.owner.get(step.id)
            item = self.by_key.get(key or "")
            if item is not None and item not in order:
                order.append(item)
            for it in self.items:
                if (
                    it.kind == "written"
                    and it.source == (key or "")
                    and it not in order
                    and it.steps[0].id == step.id
                ):
                    order.append(it)
        by_group: dict[int, list[Item]] = {}
        for it in order:
            by_group.setdefault(it.group, []).append(it)
        for it in self.items:
            if it.kind == "ext":
                by_group.setdefault(it.group, []).append(it)
        hundreds = patent.uses_hundreds(len(v) for v in by_group.values())
        titles = {g.number: g.title for g in self.plan.groups}
        groups: list[patent.ListGroup] = []
        for number in sorted(by_group):
            title = titles.get(number) or next(
                (s.group_title for s in self.plan.steps if s.group == number and s.group_title), ""
            )
            lg = patent.ListGroup(number, str(title or ""))
            for pos, it in enumerate(by_group[number], start=1):
                it.numeral = str(patent.numeral_for(number, pos, hundreds=hundreds))
            lg.entries = []
            groups.append(lg)
            self._list_items[number] = by_group[number]
        return groups

    # ------------------------------------------------------------ labels and sizes

    def _measure(self, narrow: bool = False) -> None:
        """Size the boxes. ``narrow`` keeps the smallest width and lets labels take more lines."""

        def label_w(line: str | Line) -> float:
            if isinstance(line, str):
                return text_width(line, patent.BODY, "math", 400, patent.CAPS_SPACING)
            return line.width

        for it in self.items:
            if not it.raw:
                it.raw = list(it.lines)
            it.lines = list(it.raw)
        # a badge is never broken: the card is as wide as its longest line
        badge_w = max(
            (
                text_width(text, 11.0, "mono")
                for row in self.records.values()
                for _, text, _ in badge_lines(row, self.full, 1e9)
            ),
            default=0.0,
        )
        lowest = max(BOX_MIN, math.ceil(badge_w / 8) * 8)
        for width in range(int(lowest), int(max(BOX_MAX, lowest)) + 1, 8):
            room = width - BOX_PAD
            ok = True
            for it in self.items:
                if it.kind in ("written", "ext"):
                    continue
                if narrow:  # any number of lines, but no word is split
                    words = [
                        w
                        for x in it.lines
                        if isinstance(x, str)
                        for w in x.split()
                        if not re.search(r"[_./<>]", w)  # a name may break at its marks
                    ]
                    if any(label_w(w) > room for w in words):
                        ok = False
                        break
                elif len(self._wrapped(it, room)) > 3:
                    ok = False
                    break
            self.box_w = float(width)
            if ok:
                break
        room = self.box_w - BOX_PAD
        for it in self.items:
            lines = self._wrapped(it, room)
            it.lines = lines
            it.w = self.box_w
            widest = max((label_w(x) for x in lines), default=0.0)
            it.w = max(self.box_w, min(widest + BOX_PAD, widest + BOX_PAD))
            n = len(lines)
            it.h = (
                patent.cylinder_height(n)
                if it.kind in ("cyl", "written")
                else max(16.0 * n + 20.0, 52.0)
            )
            if it.kind == "written":
                it.h = patent.cylinder_height(n)
        # one width for every box
        top = max(i.w for i in self.items) if self.items else self.box_w
        for it in self.items:
            it.w = top
        self.box_w = top

    def _stack_rows(self, k: int) -> None:
        """Fold the rows beyond ``k`` into extra columns, so the grid is at most ``k`` rows wide.

        The rows nearest the spine stay. A source that feeds its own column goes into a
        column before it, every other cell into a column after it.
        """
        rows = sorted({i.row for i in self.items})
        if len(rows) <= k:
            return
        spine_rows = [
            self.by_key[self.owner[st.id]].row for st in self.pl.spine if st.id in self.owner
        ]
        centre = rows.index(min(spine_rows)) if spine_rows else 0
        order = sorted(rows, key=lambda r: (abs(rows.index(r) - centre), r))
        main = sorted(order[:k])
        rest = set(order[k:])
        moved: dict[str, tuple[int, int]] = {}
        before: dict[int, int] = {}
        after: dict[int, int] = {}
        for (c, r), members in sorted(self._cells().items()):
            if r not in rest:
                for m in members:
                    moved[m.key] = (c * 100 + 50, r)
                continue
            feeds_own = all(
                m.kind in ("cyl", "ext", "box")
                and m.output is not None
                and (m.kind != "box" or m.steps[0].op == "load")
                and self._readers(m.output.name)
                and all(x.col == c for x in self._readers(m.output.name))
                for m in members
            )
            book = before if feeds_own else after
            n = book.get(c, 0)
            book[c] = n + 1
            sub = (n // k + 1) * (-10 if feeds_own else 10)
            for m in members:
                moved[m.key] = (c * 100 + 50 + sub, main[n % k])
        for it in self.items:
            it.col, it.row = moved[it.key]
        self._compress()

    def _fit_rows(self, limit: float) -> float:
        """Stack side rows, as few as it takes, until the figure is no wider than ``limit``."""
        saved = {i.key: (i.col, i.row) for i in self.items}
        total = 0.0
        for k in range(len({i.row for i in self.items}) - 1, 1, -1):
            for it in self.items:
                it.col, it.row = saved[it.key]
            self._stack_rows(k)
            total = self._layout(True) + 2 * MARGIN
            if total <= limit:
                break
        return total

    def _wrapped(self, it: Item, room: float) -> list[str | Line]:
        out: list[str | Line] = []
        for line in it.lines:
            if isinstance(line, str):
                parts = wrap(line, room / 1.09, patent.BODY, "math", 400)
                out.extend(parts or [line])
            else:
                out.append(line)
        return out

    def _badges(self) -> None:
        for it in self.items:
            row = None
            for s in it.steps:
                row = row or self.records.get(s.id)
            if row is None or it.kind == "written":
                continue
            it.bd = badge_band(row, it.w, self.detail)

    # ------------------------------------------------------------ layout

    def _layout(self, transposed: bool) -> float:
        """Place every item on the two axes. Return the extent on x without margins."""
        self.transposed = transposed
        cells = self._cells()
        cols = sorted({c for c, _ in cells})
        rows = sorted({r for _, r in cells})
        gated: set[int] = set()
        self.gates = {}
        for (c, r), members in cells.items():
            alt = members[0].alt
            if alt is not None and len(members) > 1 and self._leaves_set(members):
                self.gates[f"gate:{c}:{r}"] = Gate(f"gate:{c}:{r}", c, r, members)
                gated.add(c)
        for it in self.items:
            it.ea, it.eb = (it.h, it.w) if transposed else (it.w, it.h)
            it.bd_a, it.bd_b = (it.bd, 0.0) if transposed else (0.0, it.bd)
        self.col_ext = {}
        for c in cols:
            self.col_ext[c] = max(
                (it.ea for cell, ms in cells.items() if cell[0] == c for it in ms), default=0.0
            )
        col_after = {
            c: max(
                (it.bd_a for cell, ms in cells.items() if cell[0] == c for it in ms), default=0.0
            )
            for c in cols
        }
        pos = 0.0
        self.col_start, self.gutter = {}, {}
        for i, c in enumerate(cols):
            self.col_start[c] = pos
            pos += self.col_ext[c] + col_after[c]
            extra = GATE_EXTRA if c in gated else 0.0
            if transposed:  # the lanes hug the column above, the leader band is left free
                gap = GAP_A_LEAD + extra
                self.gutter[c] = pos + (extra + 12.0 if extra else 0.0) + CHANNEL_AT
            else:
                gap = GAP_A + extra
                self.gutter[c] = pos + gap / 2 + extra / 2
            if i < len(cols) - 1:
                pos += gap
        self.a_end = pos
        stack = STACK_GAP if transposed else STACK_GAP_LEAD
        self.stack = stack
        above: dict[int, float] = {}
        below: dict[int, float] = {}
        for (_, r), members in cells.items():
            total = sum(m.eb for m in members) + sum(stack + m.bd_b for m in members[:-1])
            above[r] = max(above.get(r, 0.0), total / 2)
            below[r] = max(below.get(r, 0.0), total / 2 + members[-1].bd_b)
        pos = 0.0
        self.row_center, self.row_start, self.row_end, self.channel = {}, {}, {}, {}
        for i, r in enumerate(rows):
            self.row_start[r] = pos
            self.row_center[r] = pos + above[r]
            pos += above[r] + below[r]
            self.row_end[r] = pos
            if i < len(rows) - 1:
                if r in self.wide and not transposed:
                    self.channel[r] = pos + CHANNEL_AT
                    pos += GAP_B_LEAD
                else:
                    self.channel[r] = pos + GAP_B / 2
                    pos += GAP_B
        self.b_end = pos
        for (c, r), members in cells.items():
            total = sum(m.eb for m in members) + sum(stack + m.bd_b for m in members[:-1])
            cursor = self.row_center[r] - total / 2
            for m in members:
                m.a0 = self.col_start[c] + (self.col_ext[c] - m.ea) / 2
                m.b0 = cursor
                cursor += m.eb + stack + m.bd_b
        for g in self.gates.values():
            g.a = self.col_start[g.col] + self.col_ext[g.col] + 20.0 + patent.GATE_R
            g.b = self.row_center[g.row]
        return self.b_end if transposed else self.a_end

    def _leaves_set(self, members: list[Item]) -> bool:
        names = {o.name for m in members for s in m.steps for o in s.outputs}
        inside = {s.id for m in members for s in m.steps}
        if any(names & set(s.inputs) for s in self.plan.steps if s.id not in inside):
            return True
        shared = set.intersection(*({o.name for s in m.steps for o in s.outputs} for m in members))
        return bool(shared)  # a terminal gate: the members write one array and nothing reads it

    # ------------------------------------------------------------ edges

    def _src_key(self, name: str) -> str | None:
        step = self.prod.get(name)
        if step is None:
            return f"ext:{name}" if f"ext:{name}" in self.by_key else None
        key = self.owner.get(step.id)
        if key is None:
            return None
        item = self.by_key[key]
        if item.alt is not None:
            gate = next((g for g in self.gates.values() if item in g.members), None)
            if gate is not None:
                return gate.key
        return key

    def _wire(self) -> list[tuple[str, str]]:
        """Pairs (source key, reader key), one per array and reader. Duplicates merge."""
        pairs: list[tuple[str, str]] = []
        for it in self.items:
            if it.kind == "written":
                pairs.append((it.source, it.key))
                continue
            for s in it.steps:
                for name in s.inputs:
                    src = self._src_key(name)
                    if src is None or src == it.key:
                        continue
                    if src in self.by_key and self.by_key[src].kind == "fold" and src == it.key:
                        continue
                    own = {self.owner.get(x.id) for x in it.steps}
                    prod = self.prod.get(name)
                    if prod is not None and self.owner.get(prod.id) in own:
                        continue
                    if (src, it.key) not in pairs:
                        pairs.append((src, it.key))
        for g in self.gates.values():
            for m in g.members:
                pairs.append((m.key, g.key))
        return pairs

    def _pos(self, key: str) -> tuple[int, int]:
        if key in self.gates:
            g = self.gates[key]
            return g.col, g.row
        return self.by_key[key].cell

    def _edge_geo(self, key: str) -> tuple[float, float, float, float]:
        """Card extents ``a0, a1, b0, b1`` of an item or the disc of a gate."""
        if key in self.gates:
            g = self.gates[key]
            r = patent.GATE_R
            return g.a - r, g.a + r, g.b - r, g.b + r
        it = self.by_key[key]
        return it.a0, it.a0 + it.ea, it.b0, it.b0 + it.eb

    def _route(self) -> None:
        """Route every wire, then move the last approach of a wire off a trunk of another source."""
        self._bump = {}
        tries: dict[tuple[str, str], int] = {}
        for _ in range(len(BUMPS)):
            self._route_once()
            clashes = self._clashes()
            if not clashes:
                return
            for pair in clashes:
                n = tries.get(pair, 0)
                tries[pair] = n + 1
                self._bump[pair] = BUMPS[min(n, len(BUMPS) - 1)]

    def _clashes(self) -> list[tuple[str, str]]:
        """Wires whose last run lies on a run of a wire of another source (never shared)."""
        out: list[tuple[str, str]] = []
        for i, a in enumerate(self.edges):
            for b in self.edges[i + 1 :]:
                if a.src == b.src or (a.dst == b.dst and a.dst in self.gates):
                    continue
                if a.dst == b.dst and _heads_close(a, b) and b.dst not in self.gates:
                    pair = (b.src, b.dst)  # two arrowheads that near read as one
                    if pair not in out:
                        out.append(pair)
                for x, last_x in _runs(a):
                    for y, last_y in _runs(b):
                        length = _overlap(x, y)
                        if length <= TRUNK_TOL or not (last_x or last_y):
                            continue
                        if a.dst == b.dst and last_x and last_y and length <= GATE_APPROACH:
                            continue
                        late = a if last_x and not last_y else b
                        if late.dst in self.gates:
                            continue
                        pair = (late.src, late.dst)
                        if pair not in out:
                            out.append(pair)
        return out

    def _route_once(self) -> None:
        pairs = self._wire()
        occupied = {i.cell for i in self.items}
        shift = (self.box_w / 2 - 10.0) if self.records else 0.0
        cross_shift = 0.0 if self.transposed else shift
        flow_shift = shift if self.transposed else 0.0
        entries: dict[str, list[tuple[str, str]]] = {}
        for src, dst in pairs:
            entries.setdefault(dst, []).append((src, dst))
        slot: dict[tuple[str, str], tuple[str, float]] = {}
        for group in entries.values():
            kinds: dict[str, list[tuple[str, str]]] = {"flow": [], "up": [], "down": []}
            for src, d in group:
                kinds[self._kind(src, d)].append((src, d))
            for kind, lst in kinds.items():
                lst.sort(key=lambda p: (self._edge_geo(p[0])[2], p[0]))
                for k, pair in enumerate(lst):
                    slot[pair] = (kind, (k - (len(lst) - 1) / 2) * SLOT)
        lanes: dict[tuple[str, int, str], int] = {}

        def lane(kind: str, index: int, owner: str) -> float:
            n = lanes.setdefault(
                (kind, index, owner), sum(1 for k in lanes if k[:2] == (kind, index))
            )
            return ((n + 1) // 2) * LANE * (1 if n % 2 else -1)

        self.edges = []
        for src, dst in pairs:
            kind, off = slot[(src, dst)]
            sa0, sa1, sb0, sb1 = self._edge_geo(src)
            da0, da1, db0, db1 = self._edge_geo(dst)
            (sc, sr), (dc, dr) = self._pos(src), self._pos(dst)
            scb = (sb0 + sb1) / 2
            dcb = (db0 + db1) / 2
            sca = (sa0 + sa1) / 2
            dca = (da0 + da1) / 2
            if dst in self.gates and src in self.by_key:
                # every member leaves its own right edge, runs on a bus right of the column
                bus = self.col_start[dc] + self.col_ext[dc] + 10.0
                pts = [(sa1, scb), (bus, scb), (bus, dcb), (da0, dcb)]
                self.edges.append(Edge(src, dst, self._dedupe(pts)))
                continue
            if kind in ("up", "down") and self._blocked(src, dst, occupied):
                g = self._gutter_x(sc) + lane("g", sc, src)
                p0, p1 = (sa1, scb), (da1, dcb + off + self._bump.get((src, dst), 0.0))
                pts = [p0, (g, scb), (g, p1[1]), p1]
                self.edges.append(Edge(src, dst, self._dedupe(pts)))
                continue
            if kind in ("up", "down"):
                x_src = sca + cross_shift
                x_dst = dca + cross_shift + off + self._bump.get((src, dst), 0.0)
                if kind == "up":  # the reader is before the source on b: leave b0, enter b1
                    p0, p1 = (x_src, sb0), (x_dst, db1)
                else:
                    p0, p1 = (x_src, sb1), (x_dst, db0)
                mid = (p0[1] + p1[1]) / 2
                pts = [p0] if abs(x_src - x_dst) < 0.5 else [p0, (x_src, mid), (x_dst, mid)]
                pts.append(p1)
                self.edges.append(Edge(src, dst, self._dedupe(pts)))
                continue
            bs = scb + flow_shift if src not in self.gates else scb
            bd = dcb + flow_shift + off + self._bump.get((src, dst), 0.0)
            p0, p1 = (sa1, bs), (da0, bd)
            free = all((c, sr) not in occupied for c in range(sc + 1, dc))
            if dc == sc + 1:
                g = self._gutter_x(sc)
                g += lane("g", sc, src)
                pts = [p0, (g, bs), (g, bd), p1]
            elif sr == dr and free and abs(bs - bd) < 0.5:
                pts = [p0, p1]
            elif sr == dr and free:
                g = self._gutter_x(dc - 1) + lane("g", dc - 1, f"{src}>{dst}")
                pts = [p0, (g, bs), (g, bd), p1]
            else:
                g1 = self._gutter_x(sc) + lane("g", sc, src)
                g2 = self._gutter_x(dc - 1) + lane("g", dc - 1, f"{src}>{dst}")
                rows = sorted(self.row_center)
                if dr > sr:
                    ch = self.channel[rows[rows.index(dr) - 1]]
                    self.used_gaps.add(rows[rows.index(dr) - 1])
                else:
                    ch = self.channel.get(dr, self.row_end[dr] + GAP_B / 2)
                    self.used_gaps.add(dr)
                ch += lane("c", int(ch), f"{src}>{dst}")
                pts = [p0, (g1, bs), (g1, ch), (g2, ch), (g2, bd), p1]
            self.edges.append(Edge(src, dst, self._dedupe(pts)))

    def _blocked(self, src: str, dst: str, occupied: set[tuple[int, int]]) -> bool:
        """Whether another item stands in the column between two items."""
        (sc, sr), (_, dr) = self._pos(src), self._pos(dst)
        lo, hi = sorted((sr, dr))
        return any((sc, r) in occupied for r in range(lo + 1, hi))

    def _gutter_x(self, col_rank_value: int) -> float:
        return self.gutter[col_rank_value]

    @staticmethod
    def _dedupe(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
        out: list[tuple[float, float]] = []
        for p in pts:
            if not out or abs(out[-1][0] - p[0]) > 0.01 or abs(out[-1][1] - p[1]) > 0.01:
                out.append(p)
        return out

    def _kind(self, src: str, dst: str) -> str:
        (sc, sr), (dc, dr) = self._pos(src), self._pos(dst)
        if sc == dc and src not in self.gates:
            return "up" if dr < sr else "down" if dr > sr else "flow"
        return "flow"

    # ------------------------------------------------------------ real coordinates

    def _xy(self, a: float, b: float) -> tuple[float, float]:
        return (b, a) if self.transposed else (a, b)

    def _card(self, it: Item) -> Box:
        x, y = self._xy(it.a0, it.b0)
        return Box(x, y, it.w, it.h)

    # ------------------------------------------------------------ drawing

    def _draw(self, x0: float, y0: float) -> float:
        scene, theme = self.scene, self.theme
        c = theme.colors
        shift = Box(x0, y0, 0, 0)
        g = scene.group(role="edges")
        segments: list[tuple[tuple[float, float], ...]] = []
        for e in self.edges:
            pts = [(self._xy(a, b)[0] + x0, self._xy(a, b)[1] + y0) for a, b in e.points]
            segments.append(tuple(pts))
            patent.draw_arrow(g, theme, pts)
        for gate in self.gates.values():
            gx, gy = self._xy(gate.a, gate.b)
            patent.draw_or_gate(scene, theme, gx + x0, gy + y0)
        bottom = y0
        boxes: list[Box] = []
        for it in self.items:
            card = self._card(it).moved(x0, y0)
            boxes.append(card)
            grp = scene.group(
                role="node", node=it.steps[0].id if it.steps else it.key, title=it.key
            )
            if it.kind in ("cyl", "written"):
                patent.draw_cylinder(grp, theme, card, it.lines)
            else:
                patent.draw_box(grp, theme, card, it.lines)
            bottom = max(bottom, card.y2 + it.bd)
        for gate in self.gates.values():
            gx, gy = self._xy(gate.a, gate.b)
            boxes.append(Box(gx + x0 - 14, gy + y0 - 14, 28, 28))
        placed: list[Box] = []
        for it in sorted(self.items, key=lambda i: (i.row, i.col)):
            card = self._card(it).moved(x0, y0)
            if it.kind in ("cyl", "written"):
                anchors = tuple(patent.cylinder_anchor(card, f) for f in patent.ANCHOR_FRACTIONS)
            else:
                anchors = tuple((card.x + f * card.w, card.y) for f in patent.ANCHOR_FRACTIONS)
            others = [b for b in boxes if b != card] + placed
            lead = patent.place_leader(it.numeral, anchors, others, segments)
            patent.draw_leader(scene, theme, lead)
            self.leaders.append(lead)
            self.touching.append((it.numeral, patent.touches(lead, others, segments)))
            placed.append(lead.box)
            it_bottom = card.y2
            bottom = max(bottom, it_bottom)
        _ = (c, shift)
        return bottom

    # ------------------------------------------------------------ list

    def _list(self, groups: list[patent.ListGroup]) -> None:
        for lg in groups:
            for it in self._list_items.get(lg.number, []):
                lg.entries.append(patent.Entry(it.numeral, self._entry(it)))

    def _entry(self, it: Item) -> list[Piece]:
        size = patent.BODY
        pieces: list[Piece] = []

        def say(text: str) -> None:
            pieces.extend(_serif(text, size))

        def sym(out: Output) -> None:
            label, is_symbol = dimflow.array_label(out)
            if is_symbol:
                pieces.append(_symbol(label, size + 1))
            else:
                pieces.append(text_piece(label, size, family="math"))
            pieces.append(text_piece(",", size, family="math", glue=True))

        def shape(out: Output, mode: str) -> None:
            pieces.extend(_shape_pieces(f"{self._shape(out, mode)}{self._bytes(out)}.", size))

        mode = self.plan.mode
        step = it.steps[0] if it.steps else None
        if it.kind == "ext":
            say(f"External input {it.output.name if it.output else ''}. Made outside the plan.")
            return pieces
        if it.kind == "fold":
            say(
                f"{it.note}. {len(it.steps)} steps folded: "
                f"{it.steps[0].number} to {it.steps[-1].number}."
            )
            return pieces
        assert step is not None
        out = it.output
        title = _sentence(step.title)
        if it.kind == "written" and out is not None:
            if self.full:
                say(f"{out.file}.")
                sym(out)
                shape(out, mode)
            else:
                say(f"{out.file}. {self._dims_text([out])}.")
            return pieces
        if step.op == "load" and out is not None:
            if self.full:
                say(title)
                sym(out)
                shape(out, mode)
                if out.file:
                    say(f"File {out.file}.")
            else:
                say(f"{title} {self._dims_text(step.outputs)}.")
            self._notes_of(it, say)
            return pieces
        if it.alt is not None and self.full:
            members = ", ".join(self._numeral_of(m) for m in it.alt.members)
            say(f"{title} One of {members}.")
        elif self.full:
            say(title)
            pieces.extend(self._formula(step, size))
            words = self._change_words(step)
            if words:
                say(words)
        else:
            say(f"{title} {self._dims_text(step.outputs)}.")
        self._notes_of(it, say)
        return pieces

    def _formula(self, step: Step, size: float) -> list[Piece]:
        """The formula of a step as notation. Words after the formula stay words. No caret."""
        tex = step.formula_tex[0] if step.formula_tex else ""
        pieces: list[Piece] = []
        if tex:
            pieces = _tex_pieces(tex, size)
        elif step.formula:
            pieces = _ascii_pieces(step.formula, size)
        if pieces:
            pieces.append(text_piece(".", size, family="math", glue=True))
        return pieces

    def _numeral_of(self, step: Step) -> str:
        item = self.by_key.get(self.owner.get(step.id, ""))
        return item.numeral if item else "?"

    def _label_piece(self, out: Output) -> Piece:
        label, is_symbol = dimflow.array_label(out)
        if is_symbol:
            return symbol_piece(label, patent.BODY + 1) or _tex_fallback(label, patent.BODY)
        return text_piece(label, patent.BODY, family="math")

    def _shape(self, out: Output, mode: str) -> str:
        text = dimflow.shape_text(out, mode, table=out.rows is not None)
        extra = dimflow.variables_text(out)
        return f"{text} ({extra})" if extra else text

    def _bytes(self, out: Output) -> str:
        return f", {dimflow.bytes_text(out.bytes)}" if out.bytes is not None else ""

    def _dims_text(self, outs: Sequence[Output]) -> str:
        names: list[str] = []
        for out in outs:
            for d in out.dims:
                if d.name not in names:
                    names.append(d.name)
        return ", ".join(names)

    def _change_words(self, step: Step) -> str:
        entries = dimflow.changes(step, self.plan, spine=self.pl)
        words: list[str] = []
        for e in entries:
            if e.kind in ("joins",):
                continue
            if e.kind == "none":
                words.append("Keeps every dimension.")
                continue
            if e.kind == "replaced" and e.dim and e.into:
                size = (
                    f" ({dimflow.format_count(e.size)})"
                    if e.size is not None and (self.plan.mode == "inspect")
                    else ""
                )
                words.append(f"{e.dim} into {e.into}{size}")
            else:
                words.append(e.words)
        if not words:
            return ""
        if words == ["Keeps every dimension."]:
            return words[0]
        plain = [w for w in words if w != "Keeps every dimension."]
        return ", ".join(plain) + "."

    def _notes_of(self, it: Item, say: Any) -> None:
        for step in it.steps:
            for nid in dict.fromkeys([step.id, *[o.name for o in step.outputs]]):
                spec = self._node_spec(nid)
                if spec is None:
                    continue
                for text in spec.caveats:
                    say(_sentence(text, caveat=True))
                if self.full and spec.notes:
                    self.left_out = True  # a note is detail, the footer says where it is

    def _node_spec(self, nid: str) -> Any:
        try:
            return self.model.node(nid).spec
        except KeyError:
            return None

    # ------------------------------------------------------------ the sheet

    def build(self) -> Scene:
        self._make_items()
        if not self.items:
            return self._empty()
        self._move_sources()
        self._compress()
        groups = self._number()
        self._measure()
        self._badges()
        limit = min(self.want, MAX_WIDTH) if self.want is not None else MAX_WIDTH
        transposed, natural = self._fit(limit)
        self._route()
        if not transposed and self.used_gaps - self.wide:
            self.wide |= self.used_gaps
            natural = self._layout(False) + 2 * MARGIN
            self.used_gaps = set()
            self._route()
        scene = self.scene
        with measured_as(TEXT_FAMILY):
            self._list(groups)
            drawing_w = self.b_end if transposed else self.a_end
            drawing_h = self.a_end if transposed else self.b_end
            list_w = (
                self._beside(groups, limit, natural, drawing_w, drawing_h) if transposed else 0.0
            )
            if list_w:
                total = 2 * MARGIN + drawing_w + BESIDE_GAP + list_w
            else:
                total = max(natural, 640.0 if self.want is None else min(self.want, 640.0))
            inner = total - 2 * MARGIN
            y = title_block(
                scene, self.model, self.theme, x=MARGIN, y=40, width=inner, detail=self.detail
            )
            grid_top = y + LEADER_ROOM
            x0 = MARGIN if list_w else MARGIN + (inner - drawing_w) / 2
            bottom = self._draw(x0, grid_top)
            cap_y = bottom + 32.0 + 14.0
            patent.caption(scene, self.theme, x0 + drawing_w / 2 if list_w else total / 2, cap_y)
            if list_w:
                x = MARGIN + drawing_w + BESIDE_GAP
                y = patent.draw_list(scene, self.theme, groups, x, grid_top, list_w, columns=1)
                y = max(y, cap_y)
            else:
                columns = patent.list_columns(sum(len(g.entries) for g in groups), total)
                y = patent.draw_list(
                    scene, self.theme, groups, MARGIN, cap_y + 24.0, inner, columns=columns
                )
            y = self._tail(y + 12.0, total)
        scene.meta["layout"] = "mission"
        scene.desc = (
            f"Patent drawing of {self.model.title}: {len(self.items)} marks with reference "
            f"numerals and a description list."
        )
        return scene.fit(margin=MARGIN, min_width=total)

    def _fit(self, limit: float) -> tuple[bool, float]:
        """Choose the geometry. Return whether it runs top to bottom, and the sheet width.

        Left to right with the standard boxes, then left to right with the narrowest boxes,
        then top to bottom.
        """
        natural = self._layout(False) + 2 * MARGIN
        if natural <= limit:
            return False, natural
        self._measure(narrow=True)
        self._badges()
        natural = self._layout(False) + 2 * MARGIN
        if natural <= limit:
            return False, natural
        self._measure()
        self._badges()
        natural = self._layout(True) + 2 * MARGIN
        if natural > limit:  # still too wide: smallest boxes, then side rows stacked
            self._measure(narrow=True)
            self._badges()
            natural = self._layout(True) + 2 * MARGIN
        if natural > limit:
            natural = self._fit_rows(limit)
        return True, natural

    def _beside(
        self,
        groups: list[patent.ListGroup],
        limit: float,
        natural: float,
        drawing_w: float,
        drawing_h: float,
    ) -> float:
        """The width of a list set beside a top to bottom drawing, or 0 when below is no worse.

        Beside needs ``BESIDE_MIN`` or more. The shorter sheet wins and a tie goes below.
        """
        room = min(limit - 2 * MARGIN - drawing_w - BESIDE_GAP - BESIDE_SLACK, BESIDE_MAX)
        if room < BESIDE_MIN:
            return 0.0
        inner = max(natural, 640.0) - 2 * MARGIN
        columns = patent.list_columns(sum(len(g.entries) for g in groups), inner + 2 * MARGIN)
        below = drawing_h + 46.0 + 24.0 + patent.list_height(groups, inner, columns)
        beside = max(drawing_h + 46.0, patent.list_height(groups, room, 1))
        return room if beside < below else 0.0

    def _empty(self) -> Scene:
        scene = self.scene
        y = title_block(
            scene, self.model, self.theme, x=MARGIN, y=40, width=640, detail=self.detail
        )
        scene.text(
            MARGIN,
            y + 20,
            "The plan holds no steps.",
            size=SIZE["label"],
            fill=self.theme.colors.ink,
            family="math",
        )
        self._tail(y + 48, 704.0)
        return scene.fit(margin=MARGIN, min_width=704.0)

    def _tail(self, y: float, total: float) -> float:
        c = self.theme.colors
        scene = self.scene
        inner = total - 2 * MARGIN
        spec = self.model.spec
        # the index letters of the formulas, then the notes
        entries = index_entries(self.model, self.plan) if self.full else []
        if entries:
            stated = stated_roles(self.model, self.plan)
            y = index_key(scene, entries, self.theme, x=MARGIN, y=y + 6, width=inner, stated=stated)
            y -= 4
        marks = self._marks_key()
        if marks:
            for line in flow(_serif(marks, SIZE["small"], math_size=SIZE["small"]), inner):
                line.draw(scene, MARGIN, y + 12, fill=c.ink)
                y += 14
        notes = [t for t in (*spec.caveats, *(spec.notes if self.full else ())) if t]
        notes = [t for t in notes if not t.startswith(("Level scale:", "Folded:"))]
        notes = list(dict.fromkeys(notes))
        if notes:
            y += 28
            scene.text(MARGIN, y, "Notes", size=patent.HEADING, fill=c.ink, weight=600)
            y += 4
            for text in notes:
                text = _sentence(text, caveat=text in spec.caveats)
                lines = flow(
                    words_and_math(text, patent.BODY, math_size=patent.BODY + 1, family="math"),
                    inner,
                )
                for line in lines:
                    y += 16
                    line.draw(scene, MARGIN, y, fill=c.ink)
                y += 4
        y += 20
        g = scene.group(role="footer")
        g.line(MARGIN, y, MARGIN + inner, y, stroke=c.hair, sw=1)
        plan_text = plan_sentence(self.model)
        text = f"Schematic. {STYLE_SENTENCE} "
        text += plan_text if plan_text else f"Source: spec {spec.id}."
        lines_ = [text, self._key_sentence()]
        ext = dimflow.external_note(self.plan)
        if ext:
            lines_.append(ext)
        lines_ += [n for n in spec.notes if n.startswith("Folded:")]
        if self.left_out:
            lines_.append(NOTES_SENTENCE)
        lines_ += tall_notice(y, total)
        cursor = y + 20
        for line_ in lines_:
            for part in flow([text_piece(line_, SIZE["small"], family="math")], inner):
                part.draw(g, MARGIN, cursor, fill=c.ink)
                cursor += 14.0
        return cursor

    def _key_sentence(self) -> str:
        """The key names only the marks that appear in the drawing."""
        kinds = {i.kind for i in self.items}
        words = [KEY_WORDS["box"]] if kinds & {"box", "fold", "ext"} else []
        if kinds & {"cyl", "written"}:
            words.append(KEY_WORDS["cyl"])
        if self.gates:
            words.append(KEY_WORDS["or"])
        if "ext" in kinds:
            words.append(KEY_WORDS["ext"])
        return " ".join([*words, KEY_TAIL])

    def _marks_key(self) -> str:
        used = (
            {
                e.words[:1]
                for it in self.items
                for s in it.steps
                for e in dimflow.changes(s, self.plan, spine=self.pl)
                if e.words
            }
            if self.full
            else set()
        )
        keys = [text for mark, text in CHANGE_MARKS if mark in used]
        return ("Marks. " + " · ".join(keys) + ".") if keys else ""


def _serif(text: str, size: float, *, math_size: float | None = None) -> list[Piece]:
    """Words and ``$…$`` notation, with each ``⊂`` set as its own piece in the math family.

    The renderer sets a whole line in a sans face when the serif lacks a glyph. The sign
    ``⊂`` is notation, so the words around it keep their face.
    """
    grown = size + 1 if math_size is None else math_size
    out: list[Piece] = []
    for k, part in enumerate(text.split("⊂")):
        words = words_and_math(part, size, math_size=grown, family="math")
        if k:
            sign = math_piece(r"\subset", grown, family="math")
            out.append(replace(sign, glue=bool(out) and not text.split("⊂")[k - 1][-1:].isspace()))
            if words and not part[:1].isspace():
                words[0] = replace(words[0], glue=True)
        out.extend(words)
    return out


def _symbol(label: str, size: float) -> Piece:
    """A symbol as notation. ``V^hist`` is tried raw, braced, then as a roman word."""
    for source in (
        label,
        re.sub(r"([\^_])([A-Za-z]{2,})", r"\1{\2}", label),
        re.sub(r"([\^_])([A-Za-z]{2,})", r"\1{\\mathrm{\2}}", label),
    ):
        piece = math_piece(source, size, family="math")
        if piece.is_math:
            return piece
    return _tex_fallback(label, size)


def _tex_fallback(label: str, size: float = 14.0) -> Piece:
    return text_piece(re.sub(r"[\^_]", "", label), size, family="math")


def _split_top(tex: str) -> tuple[str, str]:
    """Split TeX at its first comma outside braces and brackets, else ``(tex, "")``."""
    depth = 0
    for i, ch in enumerate(tex):
        if ch in "{([":
            depth += 1
        elif ch in "})]":
            depth -= 1
        elif ch == "," and depth == 0 and tex[i + 1 : i + 2] == " ":
            return tex[:i].strip(), tex[i + 1 :].strip()
    return tex.strip(), ""


def _tex_pieces(tex: str, size: float) -> list[Piece]:
    """A formula in TeX, with the words that follow it. Never prints a caret."""
    whole = math_piece(tex, size + 1, family="math")
    if whole.is_math:
        return [whole]
    head, tail = _split_top(tex)
    out: list[Piece] = []
    first = math_piece(head, size + 1, family="math")
    out.append(first if first.is_math else text_piece(_plain(tex_text(head)), size, family="math"))
    if tail:
        out.append(text_piece(",", size, family="math", glue=True))
        rest = math_piece(tail, size + 1, family="math")
        if rest.is_math:
            out.append(rest)
        else:
            out.extend(words_and_math(_plain(tex_text(tail)), size, family="math"))
    return out


_SUPER = re.compile(r"([A-Za-zΑ-Ωα-ω])\^([A-Za-z0-9]+)")


def _plain(text: str) -> str:
    """Words from a text: a caret and its script become the script in parentheses."""
    return re.sub(r"\^\{?([^\s,)}]*)\}?", r"(\1)", text)


def _ascii_pieces(text: str, size: float) -> list[Piece]:
    """An ASCII formula: ``c^cc`` becomes notation, the rest stays words in the serif."""
    out: list[Piece] = []
    pos = 0
    for m in _SUPER.finditer(text):
        if m.start() > pos:
            out.extend(words_and_math(text[pos : m.start()], size, family="math"))
        glue = m.start() > pos and not text[pos : m.start()].endswith(" ")
        piece = math_piece(f"{m.group(1)}^{{\\mathrm{{{m.group(2)}}}}}", size + 1, family="math")
        out.append(
            replace(piece, glue=glue and bool(out))
            if piece.is_math
            else _tex_fallback(m.group(0), size)
        )
        pos = m.end()
    tail = text[pos:]
    if tail.strip():
        pieces = words_and_math(tail, size, family="math")
        if pieces and not tail.startswith(" ") and out:
            pieces[0] = replace(pieces[0], glue=True)
        out.extend(pieces)
    return out


def _shape_pieces(text: str, size: float) -> list[Piece]:
    """Shape text as pieces that break only after `` × ``."""
    parts = text.split(" × ")
    return [
        text_piece(part + (" ×" if k < len(parts) - 1 else ""), size, family="math")
        for k, part in enumerate(parts)
    ]


def _offsets(zero: bool = False) -> list[int]:
    out = [0] if zero else []
    for k in range(1, 12):
        out += [k, -k]
    return out


def build(model: SemanticModel, theme: Theme, *, detail: str, width: float | None = None) -> Scene:
    """Draw the patent figure of a model. The plan is ``plan_for(model)``."""
    plan = plan_for(model)
    with_text = _Sheet(model, plan, theme, detail, width)
    return with_text.build()
