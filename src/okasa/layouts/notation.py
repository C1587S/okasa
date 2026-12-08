"""The ``notation`` layout: a flow as a derivation in typeset notation (math style).

Top to bottom. Stages are bands with a heading row. The main path is one
vertical spine. Side inputs sit one layer above their consumer. A ``one_of``
group is a brace across its members, an ``each_of`` group a bracket. The edge
out of an operation carries its index signature. Under the diagram come the
definitions block (full detail), the where block and the footer. Nodes are drawn by
the ``notation`` face.

Options: ``track`` (one or two track ids), ``part`` (``all``, ``diagram``,
``definitions`` or ``where``), ``stages`` (stage tags or ids to draw) and
``stubs`` (``auto``, ``all`` or ``none``: which edges become a named stub pair).

No two texts overlap and no edge crosses a node block or a label. A label that
finds no free side moves to a line of its own. An edge that cannot route clear
becomes a stub pair, unless it is on the main path or belongs to a brace.
"""

from __future__ import annotations

import itertools
import math
import re
import warnings
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from typing import Any

from okasa.faces import FaceContext
from okasa.faces.notation import (
    BODY,
    CAPTION,
    FORMULA,
    HEADING,
    SPACE,
    SYMBOL,
    TITLE,
    Block,
    Colour,
    Line,
    NodeFacts,
    NotationFace,
    Piece,
    draw_line,
    inline,
    math_piece,
    text_piece,
)
from okasa.layouts import Detail, Layout, register
from okasa.math.errors import MathError
from okasa.math.grammar import (
    Definition,
    Grammar,
    analyse,
    definitions,
    edge_change,
    glossed,
    is_notation,
    object_tex,
    operator_parts,
    prose_words,
    provenance_entries,
    provenance_lines,
    script_tags,
    weights_input,
)
from okasa.math.parse import MathNode, parse
from okasa.provenance.doctext import is_document
from okasa.roles import ROLES
from okasa.scene.layered import LayerNode, layered_layout
from okasa.scene.parts import call_sentence, gaps_below, guard_lines, plan_sentence, role_inferred
from okasa.scene.primitives import Box, Canvas, Group, Item, Scene
from okasa.scene.text import ellipsize, text_width, wrap
from okasa.scene.wires import WIRE_LANE, clean_route, orthogonal_path
from okasa.semantics.model import EdgeView, GroupView, NodeView, SemanticModel, Track
from okasa.spec.models import ConfigRef, DataNode, OpNode
from okasa.themes import Theme

__all__ = ["PARTS", "STUBS", "NotationLayout", "NotationWarning"]

#: Values of the option ``part`` (section 12).
PARTS: tuple[str, ...] = ("all", "diagram", "definitions", "where")
#: Values of the option ``stubs`` (section 11): which edges become a named stub pair.
STUBS: tuple[str, ...] = ("auto", "all", "none")

MARGIN = 32.0  # left and right
DESIGN_WIDTH = 700.0  # px, the notebook cell and the paper text width
PAGE = 970.0  # page limit at the design width (section 12)
GAP = 32.0  # least space between two text blocks
PITCH = 140.0  # least member pitch
SIG_GAP = 52.0  # block bottom to the next baseline with a signature between
PLAIN_GAP = 34.0  # the same without a signature
HEAD_GAP = 40.0  # heading baseline to the first baseline of its band
BRACE_DEPTH = 9.0
BRACE_CLEAR = 22.0  # brace to the nearest text
BRACE_REACH = 64.0  # beyond the outer member centres
BRACE_PAD = 6.0  # outside the outer member blocks
DROP = 8.0  # members drop below the lowest member, then curve
BUNDLE = True
CURVE = 18.0  # to the junction
OUT_BRACE = 44.0  # member bottom to an output-side brace
SIG_DROP = 22.0  # block bottom to the signature baseline
SIG_SIDE = 10.0  # edge to the signature
PORT_STEP = 12.0  # between edges at one port
STUB = 24.0  # length of a cut edge (option ``stages``)
STUB_LINE = 15.0  # between the stub lines of two stages
SIG_LINE = 14.0  # block bottom to the baseline of a signature on its own line
SIG_BELOW = 18.0  # the out port moves down by this when the signature has its own line
AIR = 4.0  # least air between two texts
STUB_AIR = 6.0  # least air between stub text and a line that is not its own (section 11)
ATTEMPTS = 10  # y placements while labels or routes ask for room or a stub
TAG = 14.0  # track tag square
LARGE = 30  # with stubs=auto, a figure that draws more nodes cuts as stubs=all (section 11)
NEAR = 12.0  # no edge of another group comes this close to a brace (section 8)
CROSSINGS = 2  # in a large figure, a side line that crosses more lines is a stub pair
BESIDE = 14.0  # a side line this close to a main path line runs beside it (section 11)
BESIDE_RUN = 60.0  # beside a main path line for longer than this, a side line is a stub pair
MAX_TEXT = 300.0  # widest text line of a node block
COND = 190.0  # condition column of the definitions block, from the right end
CASE_ROW = 28.0
DEF_GAP = 40.0


class NotationWarning(UserWarning):
    """A note of the math style: a letter it chose, a fallback, a check, the page height."""


Point = tuple[float, float]


@dataclass
class Unit:
    """A node, or the members of a ``one_of`` or ``each_of`` group, placed as one."""

    id: str
    nodes: list[str]
    group: GroupView | None = None
    side: str = ""  # input or output: where the brace sits
    junction: bool = False  # members of an input-side brace meet in one output
    band: int = 0
    layer: int = 0
    main: bool = False
    offsets: list[float] = field(default_factory=list)
    left: float = 0.0
    right: float = 0.0
    x: float = 0.0


@dataclass
class Placed:
    """A drawn node: its block at a column x and a main baseline y."""

    node: NodeView
    block: Block
    x: float = 0.0
    y: float = 0.0

    @property
    def top(self) -> float:
        return self.y + self.block.top

    @property
    def bottom(self) -> float:
        return self.y + self.block.bottom

    @property
    def box(self) -> Box:
        b = self.block
        return Box(self.x + b.left, self.y + b.top, b.w, b.h)


@dataclass
class Mark:
    """A group mark: its unit, the brace line y, the tip and the junction.

    ``span`` holds the two ends of the brace, ``drawn`` its group and ``box`` its box.
    """

    unit: Unit
    base: float = 0.0  # y of the brace line
    tip: Point = (0.0, 0.0)
    junction: Point | None = None
    span: tuple[float, float] = (0.0, 0.0)
    drawn: Group | None = None
    box: Box | None = None


@dataclass
class Stub:
    """The named stub at one end of edges that are not drawn (section 11).

    ``end`` is ``to`` at a source and ``from`` at a target. ``at`` is ``node``,
    or the ``tip`` or ``junction`` of the brace of ``unit``. ``lines`` maps the
    stage index of the other ends to their nodes, one line per stage.
    """

    end: str
    at: str
    node: str
    unit: str
    origin: str
    lines: dict[int, list[NodeView]] = field(default_factory=dict)
    edges: list[EdgeView] = field(default_factory=list)

    @property
    def id(self) -> str:
        return f"stub:{self.end}:{self.origin}"


def _stage_list(value: Any) -> list[str] | None:
    if value is None:
        return None
    items = value.split(",") if isinstance(value, str) else [str(v) for v in value]
    return [i.strip() for i in items if i.strip()]


@register("notation")
class NotationLayout(Layout):
    """Typeset notation top to bottom: objects, operators, signatures, definitions, where."""

    supports = frozenset({"flow"})
    faces = frozenset({"notation"})
    tracks = True
    options = {"part": "all", "stages": None, "stubs": "auto"}

    # ------------------------------------------------------------------ build

    def build(self, model: SemanticModel, *, detail: Detail, theme: Theme) -> Scene:
        part = str(self.opt.get("part") or "all")
        if part not in PARTS:
            raise ValueError(f"unknown part {part!r}. Parts: {', '.join(PARTS)}")
        stubs = str(self.opt.get("stubs") or "auto")
        if stubs not in STUBS:
            raise ValueError(f"unknown stubs {stubs!r}. Choices: {', '.join(STUBS)}")
        stages = [g for g in model.groups if g.kind == "stage"]
        chosen = _stage_list(self.opt.get("stages"))
        if chosen is not None:
            names = {g.id: g for g in stages} | {g.tag: g for g in stages if g.tag}
            unknown = [s for s in chosen if s not in names]
            if unknown:
                valid = ", ".join(g.tag or g.id for g in stages) or "none"
                raise ValueError(f"unknown stage {', '.join(map(repr, unknown))}. Stages: {valid}")
            keep = {names[s].id for s in chosen}
            chosen = [g.id for g in stages if g.id in keep]
        builder = _Builder(model, detail, theme, self, part, chosen, stubs)
        return builder.run()


# ---------------------------------------------------------------------- builder


class _Builder:
    """One figure. Holds the state of one call of ``build``."""

    def __init__(
        self,
        model: SemanticModel,
        detail: Detail,
        theme: Theme,
        layout: NotationLayout,
        part: str,
        stages: list[str] | None,
        stubs: str = "auto",
    ) -> None:
        self.model = model
        self.detail = detail
        self.full = detail == "full"
        self.theme = theme
        self.part = part
        # section 12: a figure is its target width. Only a block or a group wider
        # than the room widens it, and the note names that block.
        self.width = layout.width or DESIGN_WIDTH
        self.fixed = True
        self.issues: list[str] = []
        self.track_ids = layout.track_ids
        self.tracks: list[Track] = [model.track(t) for t in self.track_ids]
        # section 10: a tracked dimension leaves the carried set, so its letter shows
        tracked = [t.name for t in self.tracks if t.kind == "dim"]
        self.grammar: Grammar = analyse(model, tracked)
        self.issues += self.grammar.warnings
        # information, such as the rule that gave a letter: kept in meta["issues"], not warned
        self.notes: list[str] = list(self.grammar.notes)
        self.label_family = theme.type.label
        self.title_family = theme.type.title
        self.stage_groups = [g for g in model.groups if g.kind == "stage"]
        self.chosen = stages
        # a plan: the spec says so (meta.plan), or its nodes carry config records
        self.plan_text = plan_sentence(model)
        self.plan = bool(self.plan_text) or any(n.config for n in model.nodes)
        self.files = sorted({r.file for n in model.nodes for r in n.config})
        self.scene = Scene(theme=theme, title=model.title)
        self.canvas: Canvas = self.scene  # the diagram draws into a scratch group per attempt
        self.drawn: set[str] = self._drawn_nodes()
        self.placed: dict[str, Placed] = {}
        self.extents: dict[str, Block] = {}  # the full block of each node: its column's room
        self.units: dict[str, Unit] = {}
        self.unit_of: dict[str, Unit] = {}
        self.marks: dict[str, Mark] = {}
        self.brace_boxes: list[tuple[Box, frozenset[str]]] = []  # each brace and its members
        self.stubs_mode = stubs
        self.cut: set[str] = set()  # edges drawn as a stub pair although both ends are drawn
        self.sig_below: set[str] = set()  # operations whose signature has a line of its own
        self.sig_side: dict[str, str] = {}  # a group member: the side of its signature
        self.room_above: dict[str, float] = {}  # more room for the from lines of a node
        self.room_below: dict[str, float] = {}  # more room for the to lines of a node
        self.retry = False
        self.final = True  # labels ask no more room
        self.last = True  # the last attempt draws what it has
        self.asked = False  # a label asked for room in this attempt
        self.stubbed = False  # a stub was drawn: the footer names the mark
        self.lanes: list[tuple[Box, str]] = []  # where edges surely run, with their edge key
        self.paths: list[tuple[str, Box, list[Point]]] = []  # drawn edges: key, bbox, samples
        self.rails: list[tuple[Box, str]] = []  # vertical lines no other route runs along
        self.main_keys: set[str] = set()  # drawn lines on the main path
        self.main_grid: dict[tuple[int, int], list[Point]] | None = None  # their samples
        self.labels: list[tuple[Box, str]] = []  # texts and marks placed: box, kind
        self.headings: list[Box] = []
        self.drawings: dict[str, list[Item]] = {}  # node id: the items of its block
        self.unit_edges: dict[tuple[bool, int], list[tuple[Unit, Unit]]] = {}
        self.stub_cache: dict[tuple[str, tuple[str, ...], int], list[Line]] = {}
        self.flow_bottom = 0.0  # lowest point of the last line that _flow wrote
        self.definitions: list[Definition] = []
        self.numbers: dict[str, str] = {}

    # ------------------------------------------------------------ setup

    def _carried_words(self, tail: str = "") -> str:
        """``carried unchanged``, unless a data node lists no dimensions: then nothing is known."""
        if any(n.is_data and n.dims is None and not n.is_external for n in self.model.nodes):
            return "not followed through a step that lists no dimensions"
        return "carried unchanged" + tail

    def _drawn_nodes(self) -> set[str]:
        ids = [n.id for n in self.model.nodes]
        if self.chosen is None:
            return set(ids)
        keep: set[str] = set()
        for g in self.stage_groups:
            if g.id in self.chosen:
                keep |= set(g.members)
        return keep

    def run(self) -> Scene:
        model = self.model
        ops = [n for n in self._figure_ops() if n.id in self.drawn]
        self.definitions, self.numbers = definitions(model, ops)
        self.face = NotationFace(self.grammar, self._facts(), self.issues)
        tracked_rows = frozenset(r for t in self.tracks for r in t.rows)
        self.ctx = FaceContext(self.theme, self.detail, "TB", None, tracked_rows)
        y = self._title()
        diagram = self.part in ("all", "diagram")
        if diagram:
            y = self._diagram(y)
        if self.part in ("all", "definitions") and (self.full or self.part == "definitions"):
            y = self._definitions(y + 10)
        if self.part in ("all", "where"):
            y = self._where(y + 10)
        y = self._footer(y + 14)
        self.scene.fit(margin=16.0)
        self.scene.width = max(self.scene.width, math.ceil(self.width - 0.5))
        self.scene.height = math.ceil(y + 16.0)
        self._page_rule()
        self.scene.meta["layout"] = "notation"
        self.scene.meta["part"] = self.part
        self.scene.meta["issues"] = list(dict.fromkeys(self.issues + self.notes))
        what = [f"{self.detail} detail"]
        if self.part != "all" or self.chosen is None:
            what.append(f"part {self.part}")
        if self.chosen is not None:  # a stage figure says its stages, not "part all"
            what.append(self._stages_named("stage"))
        self.scene.desc = f"{model.title}. Math style, {', '.join(what)}."
        for message in dict.fromkeys(self.issues):
            warnings.warn(f"notation: {message}", NotationWarning, stacklevel=4)
        return self.scene

    def _figure_ops(self) -> list[NodeView]:
        """Operations in figure order: stage order, then flow order."""
        stage_of = self._stage_index()
        order = {n.id: i for i, n in enumerate(self.model.nodes)}
        ops = [n for n in self.model.nodes if n.is_op]
        return sorted(ops, key=lambda n: (stage_of.get(n.id, 0), order[n.id]))

    def _stage_index(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for i, g in enumerate(self.stage_groups):
            for m in g.members:
                out.setdefault(m, i)
        return out

    # ------------------------------------------------------------ tracks

    def _track_of_node(self, node: NodeView) -> int:
        for i, t in enumerate(self.tracks, 1):
            if node.is_op and node.id in t.nodes:
                return i
            if not node.is_op and any(r.id in t.rows for r in node.rows):
                return i
        return 0

    def _track_tags(self) -> dict[str, int]:
        """Tag of each tracked index letter to its track number."""
        out: dict[str, int] = {}
        for i, t in enumerate(self.tracks, 1):
            for row_id in t.rows:
                row = self.model.row(row_id)
                letter = self.grammar.letter(row.name) if row.kind == "dim" else None
                if letter is not None and letter.tag:
                    out.setdefault(letter.tag, i)
        return out

    def _edge_tracks(self, key: str) -> list[int]:
        return [i for i, t in enumerate(self.tracks, 1) if key in t.edges]

    # ------------------------------------------------------------ facts

    def _configured(self, group: GroupView) -> str | None:
        """The member with the disc: the declared default, or the configured member in a plan."""
        if not self.plan:
            return group.declared_default
        member = group.default
        if member is None:
            return None
        node = self.model.node(member)
        return member if any(r.value is not None for r in node.config) else None

    def _facts(self, full: bool | None = None) -> dict[str, NodeFacts]:
        """What the layout knows about each node. ``full`` gives the facts of full detail."""
        full = self.full if full is None else full
        tags = self._track_tags()
        active = bool(self.tracks)
        out: dict[str, NodeFacts] = {}
        for node in self.model.nodes:
            group = next(iter(self.model.groups_of(node.id, "one_of")), None)
            group = group or next(iter(self.model.groups_of(node.id, "each_of")), None)
            kind_word = node.short if group is not None and node.is_op else None
            marked = bool(group and group.kind == "one_of" and self._configured(group) == node.id)
            track = self._track_of_node(node)
            width = 150.0 if group is not None else 300.0
            text = MAX_TEXT
            if group is not None:  # members share the width of the figure
                n = len(group.members)
                share = (self.width - 2 * MARGIN - 2 * BRACE_PAD - (n - 1) * GAP) / n - 8.0
                text = max(80.0, min(MAX_TEXT, share))
            prov = provenance_lines(node, member=group is not None, files=len(self.files),
                                    width=min(width, text)) if full else []  # fmt: skip
            if self.plan and group is not None and group.kind == "one_of":
                chosen = self._configured(group)
                if chosen is not None and chosen != node.id:
                    prov = []  # the configured member carries the record, the others none
            out[node.id] = NodeFacts(
                number=self.numbers.get(node.id) if node.is_op else None,
                kind_word=kind_word,
                marked=marked,
                extra=tuple(self._weights_lines(node)),
                provenance=tuple(prov),
                tags=tags if track else {},
                on_track=bool(track),
                dimmed=active and not track,
                width=text,
            )
        return out

    def _weights_lines(self, node: NodeView) -> list[str]:
        """``normalization …`` of a weights node (section 5, weights)."""
        spec = node.spec
        if not isinstance(spec, DataNode):
            return []
        consumers = [
            c.spec.needs_normalization
            for c in self.model.successors(node.id)
            if isinstance(c.spec, OpNode)
            and c.spec.needs_normalization
            and getattr(weights_input(self.model, c), "id", None) == node.id
        ]
        if not consumers and spec.normalization is None:
            return []
        if self.plan and self.full:
            found = None
            if node.bound is not None:
                coo = node.bound.extra.get("coo")
                found = coo.get("normalization") if isinstance(coo, Mapping) else None
            if found:
                return [f"normalization {found}"]
            # unknown is ?. A caveat of the node that states it already says it once
            if any(c.strip().lower().startswith("normalization") for c in spec.caveats):
                return []
            return ["normalization ?"]
        if spec.normalization and all(c == spec.normalization for c in consumers):
            return [f"normalization {spec.normalization}"]
        return []

    # ------------------------------------------------------------ title

    def _title(self) -> float:
        c = self.theme.colors
        g = self.scene.group(role="title")
        y = 36.0
        for line in wrap(self.model.title, self.width - 2 * MARGIN, TITLE, self.title_family, 600):
            g.text(MARGIN, y, line, size=TITLE, fill=c.ink, family=self.title_family, weight=600)
            y += 24.0
        sub = self.model.subtitle or ""
        if self.tracks:
            sub = ". ".join(self._track_title(i, t) for i, t in enumerate(self.tracks, 1)) + "."
        if self.part != "all":
            sub = f"Part: {self.part}."
        if self.chosen is not None:
            sub = (sub + " " if sub else "") + f"{self._stages_named()}."
        y -= 4.0
        for line in wrap(sub, self.width - 2 * MARGIN, BODY, self.label_family):
            g.text(MARGIN, y, line, size=BODY, fill=c.muted, family=self.label_family)
            y += 16.0
        return gaps_below(
            self.scene, self.model, self.theme, x=MARGIN, y=y + 24.0, width=self.width - 2 * MARGIN
        )

    def _stages_named(self, word: str = "Stage") -> str:
        """``Stage c`` or ``Stages a, b``: the stages a figure draws."""
        tags = [g.tag or g.id for g in self.stage_groups if g.id in (self.chosen or [])]
        return f"{word if len(tags) == 1 else word + 's'} {', '.join(tags)}"

    def _track_title(self, number: int, track: Track) -> str:
        if track.kind == "dim":  # a tracked dimension always has a letter (section 10)
            letter = self.grammar.letter(track.name)
            what = f"index {letter.tex if letter else track.name} ({track.name})"
            if letter is not None and letter.tag:
                what = f"index {letter.tag} ({track.name})"
        elif track.kind == "var":
            what = f"variable {track.name}"
        elif track.kind == "labels":
            what = f"labels of {track.name}"
        else:
            what = f"config key {track.name}"
        return f"Track {number}: {what}"

    # ------------------------------------------------------------ diagram

    def _diagram(self, y0: float) -> float:
        self._make_units()
        self.cut = self._planned_cuts()
        bands = self._bands()
        self._layers(bands)
        width = self.width
        placed_with: set[str] | None = None
        bottom = y0
        big = len(self.placed) > 120  # a very large flow gets fewer refinements
        asks = 3 if big else ATTEMPTS
        limit = asks + (2 if big else 6)  # after the asks, a few attempts for the last stubs
        for attempt in range(limit):
            if placed_with != self.sig_below:  # a signature on its own line widens its column
                self.width = width
                for _ in range(12):  # a fixed width splits the widest layer until it fits
                    fits = self._place_x(bands)
                    if fits or not self.fixed or not self._split(bands):
                        break
                self._commit_x(bands)
                placed_with = set(self.sig_below)
            # Each attempt draws into a scratch group. A label without a free place
            # asks for room, an edge without a clear route becomes a stub, and the
            # attempt is drawn again. Asks stop after ATTEMPTS. Stubs only grow, and the
            # last attempt draws what it has, so a huge flow stays fast.
            self.canvas = Group()
            self.final = attempt >= asks - 1
            self.last = attempt == limit - 1
            self.retry = False
            self.asked = False
            self.stubbed = False
            self.labels, self.lanes, self.paths, self.rails = [], [], [], []
            bottom = self._place_y(bands, y0)
            self._draw_nodes()
            self._draw_marks()
            self._draw_edges()
            self._draw_tags()
            if not self.retry:
                break
        assert isinstance(self.canvas, Group)
        units = list(self.units.values())
        reach = max((u.x + u.right for u in units), default=0.0) + MARGIN
        if reach > self.width + 0.5:
            self.width = reach
        if self.width > width + 0.5:  # section 12: only a block that cannot fit widens it
            self.issues.append(
                f"the diagram needs {math.ceil(self.width - 0.5):,} px, wider than the "
                f"{width:,.0f} px asked for. {self._too_wide(width)}"
            )
        self.diagram_bottom = bottom
        self.scene.children.extend(self.canvas.children)
        self.canvas = self.scene
        return bottom

    def _too_wide(self, width: float) -> str:
        """The sentence that names each block or group wider than the room between the margins."""
        room = width - 2 * MARGIN
        names: list[str] = []
        for u in self.units.values():
            extent = u.right - u.left
            if extent > room + 0.5:
                what = f"group {u.group.label or u.group.id}" if u.group else f"node {u.id}"
                names.append(f"The block of {what} is {math.ceil(extent):,} px wide.")
        return " ".join(names) or "A layer that cannot wrap is wider."

    def _main_pairs(self) -> set[tuple[str, str]]:
        """Consecutive units of the main path. A member stands for its group (section 11)."""
        seq: list[str] = []
        for n in self.model.main_path:
            if n in self.unit_of:
                u = self.unit_of[n].id
                if not seq or seq[-1] != u:
                    seq.append(u)
        return set(itertools.pairwise(seq))

    def _kind(self, e: EdgeView) -> str:
        """How an edge with both ends drawn is drawn: through a brace, or ``plain``."""
        su, tu = self.unit_of[e.source], self.unit_of[e.target]
        if tu.group is not None and tu.side == "input" and self._shared_in(tu, e.source):
            return "to-tip"
        if su.group is not None and su.side == "output" and e.target in self._common(su):
            return "member-out"
        if su.group is not None and su.junction:
            return "member-drop"
        return "plain"

    def _common(self, unit: Unit) -> set[str]:
        """The consumers that every member of a group feeds: they take the choice."""
        outs = [set(self._targets(m)) for m in unit.nodes]
        return set.intersection(*outs) if outs else set()

    def _partial(self, e: EdgeView) -> bool:
        """An edge from a member of an output-side brace to a consumer that not every member feeds.

        A line from the tip would claim every member (section 8). The member's own
        line would cross the brace below it. So it is a stub pair.
        """
        su = self.unit_of.get(e.source)
        if su is None or su.group is None or su.side != "output":
            return False
        return e.target not in self._common(su)

    def _protected(self, e: EdgeView) -> bool:
        """Main path edges and the edges of a brace are always drawn (section 11, stubs).

        Into a group whose brace sits below its members, only the edge into the
        member on the main path is a main path edge. The edges into the other
        members are side inputs.
        """
        if self._kind(e) != "plain":
            return True
        target = self.unit_of[e.target]
        if target.group is not None and target.side == "output":
            return (e.source, e.target) in self.main_nodes
        pair = (self.unit_of[e.source].id, target.id)
        return pair in self.main_pairs

    def _planned_cuts(self) -> set[str]:
        """Edges that the option ``stubs`` draws as a stub pair before any routing.

        ``auto``: an edge off the main path between stages that are not adjacent.
        A figure that draws more than ``LARGE`` nodes behaves as ``all``.
        ``all``: every edge off the main path that leaves its stage. ``none``: no edge.
        In ``auto`` and ``all``, an edge from a member of an output-side brace to a
        consumer that not every member feeds is a stub pair too.
        """
        self.main_pairs = self._main_pairs()
        self.main_nodes = set(itertools.pairwise(self.model.main_path))
        if self.stubs_mode == "none":
            return set()
        mode = self.stubs_mode
        if mode == "auto" and len(self.drawn) > LARGE:  # section 11: large flows
            mode = "all"
        stage = self._stage_index()
        out: set[str] = set()
        for e in self._edges():
            if e.source not in self.drawn or e.target not in self.drawn:
                continue
            if self.unit_of[e.source] is self.unit_of[e.target]:
                continue
            if self._partial(e):
                out.add(e.key)
                continue
            if self._protected(e):
                continue
            a, b = stage.get(e.source), stage.get(e.target)
            if a is None or b is None:
                continue
            if abs(a - b) > 1 or (mode == "all" and a != b):
                out.add(e.key)
        return out

    def _make_units(self) -> None:
        model = self.model
        for group in model.groups:
            if group.kind not in ("one_of", "each_of"):
                continue
            members = [m for m in group.members if m in self.drawn and m not in self.unit_of]
            if not members:
                continue
            unit = Unit(group.id, members, group)
            ins = [frozenset(self._sources(m)) for m in members]
            outs = [frozenset(self._targets(m)) for m in members]
            # section 8: a brace above only when every member takes the same inputs.
            # Otherwise below, with its tip toward the consumers that take the choice.
            if all(i == ins[0] for i in ins) and ins[0]:
                unit.side = "input"
                unit.junction = all(o == outs[0] for o in outs) and len(outs[0]) == 1
            else:
                unit.side = "output"
            self.units[unit.id] = unit
            for m in members:
                self.unit_of[m] = unit
        for node in model.nodes:
            if node.id in self.drawn and node.id not in self.unit_of:
                unit = Unit(node.id, [node.id])
                self.units[node.id] = unit
                self.unit_of[node.id] = unit
        main = set(model.main_path)
        for unit in self.units.values():
            unit.main = any(n in main for n in unit.nodes)
        # section 5: both levels share positions, so the columns come from the full blocks
        wide, ctx = self.face, self.ctx
        if not self.full:
            wide = NotationFace(self.grammar, self._facts(full=True), [])
            ctx = replace(self.ctx, detail="full")
        for node in model.nodes:
            if node.id in self.drawn:
                self.placed[node.id] = Placed(node, self.face.block(node, self.ctx))
                self.extents[node.id] = wide.block(node, ctx)

    def _edges(self) -> list[EdgeView]:
        return [e for e in self.model.edges if e.kind != "reference"]

    def _sources(self, node_id: str) -> list[str]:
        return [e.source for e in self._edges() if e.target == node_id]

    def _targets(self, node_id: str) -> list[str]:
        return [e.target for e in self._edges() if e.source == node_id]

    def _bands(self) -> list[tuple[GroupView | None, list[Unit]]]:
        stage_of = self._stage_index()
        groups = [g for g in self.stage_groups if self.chosen is None or g.id in self.chosen]
        index = {g.id: i for i, g in enumerate(groups)}
        bands: list[tuple[GroupView | None, list[Unit]]] = [(g, []) for g in groups]
        loose: list[Unit] = []
        for unit in self.units.values():
            stages = [stage_of[n] for n in unit.nodes if n in stage_of]
            gid = self.stage_groups[stages[0]].id if stages else None
            if gid is not None and gid in index:
                unit.band = index[gid]
                bands[unit.band][1].append(unit)
            else:
                loose.append(unit)
        if not bands:
            bands = [(None, [])]
        free = {id(u) for u in loose}
        for unit in loose:  # unstaged: the band of a neighbour, else the first
            near = [self.unit_of[n] for n in self._neighbours(unit) if n in self.unit_of]
            staged = [u for u in near if id(u) not in free]
            unit.band = staged[0].band if staged else 0
            bands[unit.band][1].append(unit)
        order = {n.id: i for i, n in enumerate(self.model.nodes)}
        for _, units in bands:
            units.sort(key=lambda u: min(order[n] for n in u.nodes))
        kept = [b for b in bands if b[1]] or bands[:1]
        for k, (_, units) in enumerate(kept):
            for unit in units:
                unit.band = k
        return kept

    def _neighbours(self, unit: Unit) -> list[str]:
        out: list[str] = []
        for n in unit.nodes:
            out += self._targets(n) + self._sources(n)
        return [n for n in out if n in self.drawn]

    def _unit_edges(self, drawn: bool = False) -> list[tuple[Unit, Unit]]:
        """Edges between units. ``drawn``: without the edges that are drawn as stubs."""
        key = (drawn, len(self.cut) if drawn else -1)  # the cut only grows
        if key in self.unit_edges:
            return self.unit_edges[key]
        out: dict[tuple[int, int], tuple[Unit, Unit]] = {}
        for e in self._edges():
            if drawn and e.key in self.cut:
                continue
            if e.source in self.unit_of and e.target in self.unit_of:
                a, b = self.unit_of[e.source], self.unit_of[e.target]
                if a is not b:
                    out.setdefault((id(a), id(b)), (a, b))
        self.unit_edges[key] = list(out.values())
        return self.unit_edges[key]

    def _layers(self, bands: list[tuple[GroupView | None, list[Unit]]]) -> None:
        """Longest path inside each band, side inputs as late as possible (section 11)."""
        edges = self._unit_edges()
        base = 0
        self.band_layers: list[list[int]] = []
        for _, units in bands:
            inside = {id(u) for u in units}
            preds: dict[int, list[Unit]] = {id(u): [] for u in units}
            succs: dict[int, list[Unit]] = {id(u): [] for u in units}
            for a, b in edges:
                if id(a) in inside and id(b) in inside:
                    preds[id(b)].append(a)
                    succs[id(a)].append(b)
            order = _topological(units, preds)
            layer: dict[int, int] = {}
            for u in order:
                layer[id(u)] = max((layer[id(p)] + 1 for p in preds[id(u)]), default=0)
            for u in reversed(order):
                if u.main or not succs[id(u)]:
                    continue
                latest = min(layer[id(s)] for s in succs[id(u)]) - 1
                layer[id(u)] = max(layer[id(u)], latest)
            self._side_outputs_last(units, preds, succs, layer)
            _own_group_layers(units, layer)
            depth = max(layer.values(), default=0) + 1
            for u in units:
                u.layer = base + layer[id(u)]
            self.band_layers.append(list(range(base, base + depth)))
            base += depth
        self.n_layers = base

    def _side_outputs_last(
        self,
        units: list[Unit],
        preds: Mapping[int, list[Unit]],
        succs: Mapping[int, list[Unit]],
        layer: dict[int, int],
    ) -> None:
        """A side output that nothing reads, on the layer of a group, goes last in its band.

        A node off a group never shares its layer (section 11). A side input
        moves one layer down and so stays just above its consumer. A chain that
        no edge joins to the rest of its band, and that no node of the flow
        reads, has no consumer to stay above. One layer down it would sit among
        the lines that leave the brace (DSCIM, the uncollapsed factors). So it
        goes after every other node of the band: as late as possible.
        """
        braced = {layer[id(u)] for u in units if u.group is not None}
        islands: list[list[Unit]] = []
        for part in _parts(units, preds, succs):
            nodes = {n for v in part for n in v.nodes}
            read = {t for n in nodes for t in self._targets(n)}
            on_brace = any(v.group is None and layer[id(v)] in braced for v in part)
            if on_brace and read <= nodes and not any(v.main for v in part):
                islands.append(part)
        moved = {id(v) for part in islands for v in part}
        rest = [layer[id(u)] for u in units if id(u) not in moved]
        if not islands or not rest:
            return
        end = max(rest) + 1
        for part in islands:
            top = min(layer[id(v)] for v in part)
            for v in part:
                layer[id(v)] += end - top

    # ------------------------------------------------------------ x

    def _extent(self, node_id: str) -> Box:
        """The room of a node around its column, with its signature when it has its own line.

        The room is that of the full block at both levels, so the two levels
        share their columns (section 5). A signature on its own line is centred
        on the column, for a group member too, so it stays in its own column (M1).
        """
        b = self.extents[node_id]
        left, right = b.left, b.right
        if node_id in self.sig_below:
            w = self._signature_width(node_id)
            left, right = min(left, -w / 2 - 2.0), max(right, w / 2 + 2.0)
        return Box(left, b.top, right - left, b.h)

    def _signature_width(self, node_id: str) -> float:
        return math_piece(self.grammar.signature(self.placed[node_id].node), BODY).width

    def _column_span(self, node_id: str) -> tuple[float, float] | None:
        """The x range of a group member's column: halfway to each neighbour, the margin at an end.

        A member's signature stays inside it, so its nearest line is its own (M1).
        ``None`` for a node outside a group.
        """
        unit = self.unit_of.get(node_id)
        if unit is None or unit.group is None or node_id not in unit.nodes:
            return None
        xs = [self.placed[m].x for m in unit.nodes]
        k = unit.nodes.index(node_id)
        lo = (xs[k - 1] + xs[k]) / 2 if k else MARGIN
        hi = (xs[k] + xs[k + 1]) / 2 if k + 1 < len(xs) else self.width - MARGIN
        return lo, hi

    def _own_line(self, node_id: str, width: float) -> float:
        """The left end of a member's signature on its own line (M1).

        It is centred on the member's column and moves only as far as its column
        span and the margins ask.
        """
        x = self.placed[node_id].x - width / 2
        span = self._column_span(node_id)
        if span is not None:
            x = min(max(x, span[0]), span[1] - width)
        return self._clamp_x(x, width)

    def _unit_extent(self, unit: Unit) -> None:
        blocks = [self._extent(n) for n in unit.nodes]
        if unit.group is None:
            unit.offsets = [0.0]
            unit.left, unit.right = blocks[0].x, blocks[0].x2
            return
        n = len(blocks)
        # members keep 24 px between blocks. Signatures on their own line only need air
        plain = [self.extents[m] for m in unit.nodes]
        widest = max(b.w for b in plain)
        lines = [b.w for b, m in zip(blocks, plain, strict=True) if b.w > m.w + 0.5]
        least = max(PITCH, widest + GAP, max(lines, default=0.0) + 8.0)
        pitch = self._pitch(blocks, widest, least)
        for _ in range(3):  # an end member's own signature line takes its room outward (M1)
            wider = self._outward(unit, blocks, pitch)
            if wider == blocks:
                break
            blocks, pitch = wider, self._pitch(wider, widest, least)
        unit.offsets = [(k - n // 2 - 0.5) * pitch for k in range(1, n + 1)]
        lo = unit.offsets[0] + blocks[0].x - BRACE_PAD
        hi = unit.offsets[-1] + blocks[-1].x2 + BRACE_PAD
        unit.left = min(lo, unit.offsets[0] - BRACE_REACH)
        unit.right = max(hi, unit.offsets[-1] + BRACE_REACH)
        for off, b in zip(unit.offsets, blocks, strict=True):
            unit.left = min(unit.left, off + b.x)
            unit.right = max(unit.right, off + b.x2)

    def _pitch(self, blocks: list[Box], widest: float, least: float) -> float:
        """The member pitch: ``least``, or less when a fixed width cannot hold the group."""
        n = len(blocks)
        room = self.width - 2 * MARGIN - 2 * BRACE_PAD
        if not (self.fixed and n > 1 and (n - 1) * least + widest > room):
            return least
        # design: open. The page asks for at least 140 px. A fixed width wins, and
        # the blocks still keep 24 px between them.
        outer = max(BRACE_REACH, -blocks[0].x + BRACE_PAD)
        outer += max(BRACE_REACH, blocks[-1].x2 + BRACE_PAD)
        return max(widest + GAP, (room + 2 * BRACE_PAD - outer) / (n - 1))

    def _outward(self, unit: Unit, blocks: list[Box], pitch: float) -> list[Box]:
        """The rooms of a group's members, with an end member's own signature line moved outward.

        Half a pitch holds the inner part of the line, so the line stays in its
        member's column span (M1). The rest takes room on the outer side.
        """
        out = list(blocks)
        if len(out) < 2:
            return out
        for k in (0, len(out) - 1):
            node_id = unit.nodes[k]
            if node_id not in self.sig_below:
                continue
            w = self._signature_width(node_id)
            reach = w - min(w / 2, pitch / 2 - AIR) + 2.0  # from the column to its outer end
            b = out[k]
            last = k > 0
            if last and reach > b.x2 + 0.01:
                out[k] = Box(b.x, b.y, reach - b.x, b.h)
            elif not last and -reach < b.x - 0.01:
                out[k] = Box(-reach, b.y, b.x2 + reach, b.h)
        return out

    def _place_x(self, bands: list[tuple[GroupView | None, list[Unit]]]) -> bool:
        """Columns of every unit around a fixed spine. Return whether the figure fits.

        The layered engine gives a first order. Then each layer is packed near
        the barycentre of its neighbours, 24 px apart, with the spine fixed.
        When the figure is too wide, side units move to the other side of the
        spine while that makes it narrower.
        """
        units = [u for _, us in bands for u in us]
        if not units:
            self.spine_x = None
            self.span = 0.0
            return True
        for u in units:
            self._unit_extent(u)
        # section 12: a block or a group wider than the room widens the figure to its
        # width, before the layers wrap, so the spine stays one vertical line
        widest = max(u.right - u.left for u in units) + 2 * MARGIN
        if widest > self.width + 0.5:
            self.width = widest
        edges = [(a, b) for a, b in self._unit_edges(drawn=True) if b.layer > a.layer]
        nodes = [
            LayerNode(u.id, u.right - u.left, 20.0, rank=u.layer, anchor=-u.left) for u in units
        ]
        spine = [u.id for u in units if u.main]
        laid = layered_layout(
            nodes,
            [(a.id, b.id) for a, b in edges],
            direction="TB",
            node_gap=GAP,
            columns=[spine] if len(spine) > 1 else (),
        )
        start = {u.id: laid.boxes[u.id].x - u.left for u in units}
        if spine:
            xs = sorted(start[s] for s in spine)
            for s in spine:
                start[s] = xs[len(xs) // 2]
        self.spine_x = start[spine[0]] if spine else None
        room = self.width - 2 * MARGIN
        flips: set[str] = set()
        span = self._relax(units, start, flips)
        if span > room and self.spine_x is not None:
            sides = [u for u in units if not u.main]
            sides.sort(key=lambda u: (-(u.right - u.left), u.id))
            for u in sides[:12]:
                trial = flips ^ {u.id}
                width = self._relax(units, start, trial)
                if width < span - 0.5:
                    flips, span = trial, width
                if span <= room:
                    break
            span = self._relax(units, start, flips)
        if span > room and self.fixed:
            span = self._clamp(units, room)
        self.span = span
        return span <= room + 0.5

    def _clamp(self, units: list[Unit], room: float) -> float:
        """Pack every layer inside one window of the figure width. Return the new width.

        The window is centred on the spine. Walls at its ends weigh more than the
        spine, so a layer that cannot keep the spine still stays inside.
        """
        lo = min(u.x + u.left for u in units)
        hi = max(u.x + u.right for u in units)
        centre = self.spine_x if self.spine_x is not None else (lo + hi) / 2
        left = centre - room / 2
        rows: dict[int, list[Unit]] = {}
        for u in units:
            rows.setdefault(u.layer, []).append(u)
        for row in rows.values():
            row.sort(key=lambda u: (u.x, u.id))
            desired = [left, *(u.x for u in row), left + room]
            weights = [1e9, *(1e3 if u.main else 1.0 for u in row), 1e9]
            gaps = [-row[0].left]
            gaps += [row[i].right + GAP - row[i + 1].left for i in range(len(row) - 1)]
            gaps.append(row[-1].right)
            placed = _isotonic(desired, weights, gaps)
            for u, x in zip(row, placed[1:-1], strict=True):
                u.x = x
        lo = min(u.x + u.left for u in units)
        hi = max(u.x + u.right for u in units)
        return hi - lo

    def _relax(self, units: list[Unit], start: Mapping[str, float], flips: set[str]) -> float:
        """Pack every layer from the start columns. Return the width of the figure."""
        for u in units:
            u.x = start[u.id]
        rows: dict[int, list[Unit]] = {}
        for u in units:
            rows.setdefault(u.layer, []).append(u)
        neighbours: dict[str, list[Unit]] = {u.id: [] for u in units}
        for a, b in self._unit_edges(drawn=True):
            neighbours[a.id].append(b)
            neighbours[b.id].append(a)
        lanes = self._spine_lanes(units)
        for sweep in range(6):
            layers = sorted(rows) if sweep % 2 == 0 else sorted(rows, reverse=True)
            for layer in layers:
                self._pack_row(rows[layer], neighbours, lanes.get(layer, False), flips)
        lo = min(u.x + u.left for u in units)
        hi = max(u.x + u.right for u in units)
        return hi - lo

    def _commit_x(self, bands: list[tuple[GroupView | None, list[Unit]]]) -> None:
        """Shift the placed columns inside the margins and centre them."""
        units = [u for _, us in bands for u in us]
        if not units:
            return
        lo = min(u.x + u.left for u in units)
        hi = max(u.x + u.right for u in units)
        span = hi - lo
        room = self.width - 2 * MARGIN
        shift = MARGIN - lo + max(0.0, (room - span) / 2)
        if span > room and not self.fixed:  # section 12: a wider canvas
            self.width = span + 2 * MARGIN
        for u in units:
            u.x += shift
        if self.spine_x is not None:
            self.spine_x += shift
        for u in units:
            for n, off in zip(u.nodes, u.offsets, strict=True):
                self.placed[n].x = u.x + off

    def _split(self, bands: list[tuple[GroupView | None, list[Unit]]]) -> bool:
        """Wrap each layer wider than the figure into rows above it. ``False`` when none can.

        The spine unit and the units nearest to it stay. The others move to new
        layers just above, packed left to right. A moved unit keeps its inputs
        above and its consumers below.
        """
        units = [u for _, us in bands for u in us]
        rows: dict[int, list[Unit]] = {}
        for u in units:
            rows.setdefault(u.layer, []).append(u)
        room = self.width - 2 * MARGIN

        def width(row: list[Unit]) -> float:
            return sum(u.right - u.left for u in row) + GAP * (len(row) - 1)

        changed = False
        for layer in sorted(rows, reverse=True):
            row = sorted(rows[layer], key=lambda u: (u.x, u.id))
            if width(row) <= room or len(row) < 2:
                continue
            spine = [u for u in row if u.main]
            ref = self.spine_x if self.spine_x is not None else row[len(row) // 2].x
            keep = list(spine)
            for u in sorted(row, key=lambda u: (abs(u.x - ref), u.id)):
                if u not in keep and width([*keep, u]) <= room:
                    keep.append(u)
            if not keep:
                keep = [row[0]]
            rest = [u for u in row if u not in keep]
            if not rest:
                continue
            packed: list[list[Unit]] = [[]]
            for u in rest:
                if packed[-1] and width([*packed[-1], u]) > room:
                    packed.append([])
                packed[-1].append(u)
            moved = {id(u) for u in rest}
            for u in units:
                if u.layer >= layer and id(u) not in moved:
                    u.layer += len(packed)
            for k, group in enumerate(packed):
                for u in group:
                    u.layer = layer + k
            changed = True
        if changed:
            self._band_layers(bands)
        return changed

    def _band_layers(self, bands: list[tuple[GroupView | None, list[Unit]]]) -> None:
        self.band_layers = [sorted({u.layer for u in units}) for _, units in bands]

    def _spine_lanes(self, units: list[Unit]) -> dict[int, bool]:
        """Layers that a spine edge crosses without a spine unit in them."""
        main = [u for u in units if u.main]
        out: dict[int, bool] = {}
        for a, b in self._unit_edges(drawn=True):
            if a.main and b.main and b.layer > a.layer + 1:
                for layer in range(a.layer + 1, b.layer):
                    if not any(u.layer == layer for u in main):
                        out[layer] = True
        for u in main:
            if any(s not in self.drawn for n in u.nodes for s in self._sources(n)):
                first = self.band_layers[u.band][0]
                for layer in range(first, u.layer):
                    if not any(v.layer == layer for v in main):
                        out[layer] = True
            after = self._main_next(u)
            if after is not None and after not in self.drawn:  # the spine leaves as a stub
                for layer in range(u.layer + 1, self.band_layers[u.band][-1] + 1):
                    if not any(v.layer == layer for v in main):
                        out[layer] = True
        return out

    def _main_next(self, unit: Unit) -> str | None:
        """The main path node after a unit, or ``None`` at the end of the path."""
        path = list(self.model.main_path)
        found = [i for i, n in enumerate(path) if n in unit.nodes]
        if not found:
            return None
        for n in path[max(found) + 1 :]:
            if n not in unit.nodes:
                return n
        return None

    def _pack_row(
        self,
        row: list[Unit],
        neighbours: Mapping[str, list[Unit]],
        lane: bool,
        flips: set[str],
    ) -> None:
        """Place the units of one layer near their neighbours, apart, the spine fixed.

        A unit in ``flips`` wants the mirror of its place across the spine.
        """
        want: dict[str, float] = {}
        for u in row:
            if u.main and self.spine_x is not None:
                want[u.id] = self.spine_x
                continue
            near = [v.x for v in neighbours[u.id]]
            want[u.id] = sum(near) / len(near) if near else u.x
            if u.id in flips and self.spine_x is not None:
                mirror = 2 * self.spine_x - want[u.id]
                want[u.id] = mirror + (1.0 if mirror >= self.spine_x else -1.0)
        items: list[tuple[float, float, float, float, str]] = []  # want, left, right, weight, id
        for u in row:
            weight = 1e6 if (u.main and self.spine_x is not None) else 1.0
            items.append((want[u.id], u.left, u.right, weight, u.id))
        if lane and self.spine_x is not None and not any(u.main for u in row):
            items.append((self.spine_x, -GAP / 2, GAP / 2, 1e6, ""))
        items.sort(key=lambda t: (t[0], t[4]))
        desired = [t[0] for t in items]
        weights = [t[3] for t in items]
        gaps = [items[i][2] + GAP - items[i + 1][1] for i in range(len(items) - 1)]
        placed = _isotonic(desired, weights, gaps)
        for (_, _, _, _, uid), x in zip(items, placed, strict=True):
            if uid:
                self.units[uid].x = x

    # ------------------------------------------------------------ y

    def _place_y(self, bands: list[tuple[GroupView | None, list[Unit]]], y0: float) -> float:
        c = self.theme.colors
        self.headings = []
        self.band_tops: list[tuple[str, float]] = []
        self.stubs = self._stub_groups()
        self.room_in: dict[str, float] = {}  # node or unit id: room above for from lines
        self.room_out: dict[str, float] = {}  # node or unit id: room below for to lines
        for st in self.stubs:
            lines = STUB + 16.0 + sum(_pitches(self._stub_lines(st)))
            if st.end == "from":
                self.room_in[st.origin] = lines + self.room_above.get(st.origin, 0.0)
            else:
                self.room_out[st.origin] = lines + self.room_below.get(st.origin, 0.0)
        for node, extra in self.room_below.items():  # room a signature asked for
            self.room_out.setdefault(node, extra)
        bottom = y0
        last_row: list[Unit] = []
        for k, (group, units) in enumerate(bands):
            by_layer: dict[int, list[Unit]] = {}
            for u in units:
                by_layer.setdefault(u.layer, []).append(u)
            heading = y0 if k == 0 else bottom + self._after(last_row)
            if group is not None:
                g = self.canvas.group(role="heading", data={"stage": group.id})
                x = MARGIN
                if group.tag:
                    tag = ellipsize(group.tag, 60.0, HEADING, self.label_family, 600)
                    g.text(x, heading, tag, size=HEADING, fill=c.ink,
                           family=self.label_family, weight=600)  # fmt: skip
                    x += max(16.0, text_width(tag, HEADING, self.label_family, 600) + 6.0)
                words = ellipsize(group.label or group.id, self.width - MARGIN - x, HEADING,
                                  self.label_family)  # fmt: skip
                g.text(x, heading, words, size=HEADING, fill=c.ink, family=self.label_family)
                self.headings.append(Box(MARGIN, heading - HEADING, self.width, HEADING + 4))
                end = x + text_width(words, HEADING, self.label_family)
                words_box = Box(MARGIN, heading - HEADING, end - MARGIN, HEADING + 4)
                self.labels.append((words_box, "text"))  # no edge crosses the words
                self.band_tops.append((group.tag or group.id, heading - HEADING - 12.0))
            anchor = heading
            for i, layer in enumerate(sorted(by_layer)):
                row = by_layer[layer]
                braced = any(u.group is not None and u.side == "input" for u in row)
                asc = max(-self.placed[n].block.top for u in row for n in u.nodes)
                gap = HEAD_GAP if i == 0 else self._after(last_row)
                if braced:
                    base = anchor + max(gap - 12.0, BRACE_CLEAR) + BRACE_DEPTH + BRACE_CLEAR + asc
                else:
                    base = max(anchor + gap, anchor + asc + 12.0)
                for u in row:  # room for the from lines above a node or a brace tip
                    for n in u.nodes:
                        if n in self.room_in:
                            need = 10.0 + self.room_in[n] - self.placed[n].block.top
                            base = max(base, anchor + need)
                    if u.id in self.room_in:
                        top = max(-self.placed[n].block.top for n in u.nodes)
                        need = 10.0 + self.room_in[u.id] + BRACE_CLEAR + BRACE_DEPTH + top
                        base = max(base, anchor + need)
                for u in row:
                    for n in u.nodes:
                        self.placed[n].y = base
                anchor = max(self._unit_bottom(u, base) for u in row)
                bottom = anchor
                last_row = row
        return bottom + self._after(last_row, end=True) - 10.0

    def _unit_bottom(self, unit: Unit, base: float) -> float:
        """The lowest point a unit takes: its blocks, own signature lines, brace and to lines."""
        low = base
        for n in unit.nodes:
            b = base + self.placed[n].block.bottom
            if n in self.sig_below:
                b += SIG_BELOW
            low = max(low, b + self.room_out.get(n, 0.0))
        members = max(base + self.placed[n].block.bottom for n in unit.nodes)
        under = self.room_out.get(unit.id, 0.0)
        if unit.group is not None and unit.side == "output":
            return max(low, members + self._brace_drop(unit) + BRACE_DEPTH + under)
        if unit.group is not None and unit.junction:
            return max(low, members + DROP + CURVE + under)
        return low

    def _brace_drop(self, unit: Unit) -> float:
        """From the lowest member block to an output-side brace: 44 px, more below a member stub.

        A stub of a member to a consumer that not every member feeds hangs
        between the member and the brace. The brace keeps 12 px below its text.
        """
        low = max(self.placed[n].block.bottom for n in unit.nodes)
        drop = OUT_BRACE
        for n in unit.nodes:
            room = getattr(self, "room_out", {}).get(n, 0.0)
            if room:
                b = self.placed[n].block.bottom + 2.0 + (SIG_BELOW if n in self.sig_below else 0.0)
                drop = max(drop, b - low + room + NEAR)
        return drop

    def _after(self, row: list[Unit], end: bool = False) -> float:
        """Room below a layer: more when a signature sits on an edge that leaves it."""
        signed = any(self._signed(u) for u in row)
        if end:
            return 34.0 if not signed else 50.0
        return SIG_GAP if signed else PLAIN_GAP

    def _signed(self, unit: Unit) -> bool:
        """Whether a signature sits on an edge just below the unit."""
        if unit.group is not None:
            if unit.side == "output":
                return False  # the signatures sit above the brace
            if unit.junction:
                return True
            return any(self.model.node(n).is_op and self._targets(n) for n in unit.nodes)
        node = self.model.node(unit.nodes[0])
        return node.is_op and bool(self._targets(node.id))

    # ------------------------------------------------------------ nodes

    def _draw_nodes(self) -> None:
        """Draw each node block. A block does not move inside its group, so it is drawn once."""
        self.block_rects: list[tuple[str, float, float, float, float]] | None = None
        for node_id, p in self.placed.items():
            if node_id not in self.drawings:
                geometry = self.face.measure(p.node, self.ctx)
                holder = Group()
                self.face.draw(holder, p.node, geometry, self.ctx)
                # the ports are anchors for the canvas and the tracks
                self.drawings[node_id] = [*holder.children, *geometry.ports.values()]
            g = self.canvas.group(node=node_id, role="node", dx=p.x + p.block.left, dy=p.top)
            g.children = list(self.drawings[node_id])

    # ------------------------------------------------------------ marks

    def _draw_marks(self) -> None:
        c = self.theme.colors
        sw = self.theme.strokes.op
        self.marks = {}
        self.brace_boxes = []
        for unit in self.units.values():
            if unit.group is None:
                continue
            first = self.placed[unit.nodes[0]]
            last = self.placed[unit.nodes[-1]]
            x0 = min(first.x + first.block.left - BRACE_PAD, first.x - BRACE_REACH)
            x1 = max(last.x + last.block.right + BRACE_PAD, last.x + BRACE_REACH)
            if unit.side == "output" and len(unit.nodes) > 1:  # it covers an end member's own line
                if unit.nodes[0] in self.sig_below:
                    x = self._own_line(unit.nodes[0], self._signature_width(unit.nodes[0]))
                    x0 = min(x0, max(x - BRACE_PAD, MARGIN))
                if unit.nodes[-1] in self.sig_below:
                    w = self._signature_width(unit.nodes[-1])
                    x = self._own_line(unit.nodes[-1], w)
                    x1 = max(x1, min(x + w + BRACE_PAD, self.width - MARGIN))
            tracked = any(self._track_of_node(self.placed[n].node) for n in unit.nodes)
            colour = c.ink if (tracked or not self.tracks) else c.muted
            g = self.canvas.group(role="brace", data={"group": unit.group.id})
            top = min(self.placed[n].top for n in unit.nodes)
            low = max(self.placed[n].bottom for n in unit.nodes)
            if unit.side == "output":
                base = low + self._brace_drop(unit)
                tip = _brace(g, x0, base, x1, base, BRACE_DEPTH, 1.0, colour, sw, unit.x,
                             bracket=unit.group.kind == "each_of")  # fmt: skip
            else:
                base = top - BRACE_CLEAR
                tip = _brace(g, x0, base, x1, base, BRACE_DEPTH, -1.0, colour, sw, unit.x,
                             bracket=unit.group.kind == "each_of")  # fmt: skip
            if unit.group.kind == "each_of":
                ty = tip[1] - 3.0 if unit.side != "output" else tip[1] + 11.0
                g.text(tip[0] + 6.0, ty, "each of", size=CAPTION, fill=c.muted,
                       family=self.label_family, italic=True)  # fmt: skip
            box = g.bbox()
            if box is not None:  # labels keep clear of a brace. Edges of other groups too
                self.labels.append((box, "mark"))
                self.brace_boxes.append((box, frozenset(unit.nodes)))
            mark = Mark(unit, base, tip, span=(x0, x1), drawn=g, box=box)
            if unit.junction:
                mark.junction = (unit.x, low + DROP + CURVE)
            self.marks[unit.id] = mark

    def _draw_choice_labels(self) -> None:
        """``one of <label>`` beside the tip of each ``one_of`` brace (section 8).

        It names the choice, so a stub or a footer that names the group points
        at a word of the figure. It sits beside the tip as ``each of`` does, on
        the side where the brace reaches further, else on the other side. The
        lines of the brace are drawn first, so it keeps clear of them. Lines of
        other groups keep 12 px from it, as from the brace.
        """
        c = self.theme.colors
        for unit in self.units.values():
            mark = self.marks.get(unit.id)
            group = unit.group
            if group is None or group.kind != "one_of" or mark is None or mark.drawn is None:
                continue
            name = f"one of {group.label or group.id}"
            asc, desc = 0.72 * CAPTION, 0.24 * CAPTION
            tx, ty = mark.tip
            y = ty - 3.0 if unit.side != "output" else ty + 11.0
            x0, x1 = mark.span
            spots: list[tuple[str, Box]] = []
            for right in (True, False):  # a name longer than the room ends in an ellipsis
                room = self.width - MARGIN - tx - 6.0 if right else tx - 6.0 - MARGIN
                text = ellipsize(name, max(room, 80.0), CAPTION, self.label_family)
                w = text_width(text, CAPTION, self.label_family)
                x = tx + 6.0 if right else tx - 6.0 - w
                spots.append((text, Box(x, y - asc, w, asc + desc)))
            if tx - x0 > x1 - tx:  # more room on the left
                spots.reverse()
            own = {e.key for e in self._edges() if e.source in unit.nodes or e.target in unit.nodes}
            own |= {s.id for s in self.stubs if s.unit == unit.id}
            scores = [self._conflicts(b, own, air=NEAR, mark=mark.box) for _, b in spots]
            text, box = spots[scores.index(min(scores))]
            mark.drawn.text(box.x, y, text, size=CAPTION, fill=c.muted, family=self.label_family,
                            italic=True)  # fmt: skip
            self.labels.append((box, "text"))
            members = frozenset(unit.nodes)
            self.brace_boxes = [(b.union(box) if m == members else b, m)
                                for b, m in self.brace_boxes]  # fmt: skip

    # ------------------------------------------------------------ edges

    def _plans(self) -> list[tuple[EdgeView, str]]:
        """Every drawn line with how it runs. Stubs are drawn per end by ``_draw_stubs``.

        A member of an output-side brace or of a junction keeps its line to the
        brace when the common output is cut: the stub then hangs from the tip.
        A member of an output-side brace drops one line into it, however many
        consumers take the choice. The tip fans out to them (M2).
        """
        done: set[tuple[str, str]] = set()
        plans: list[tuple[EdgeView, str]] = []
        self.member_edges: dict[str, list[EdgeView]] = {}  # a member's one line: its edges

        def member_out(e: EdgeView) -> None:
            if e.source not in self.member_edges:
                plans.append((e, "member-out"))
            self.member_edges.setdefault(e.source, []).append(e)

        for e in self._edges():
            s_in, t_in = e.source in self.drawn, e.target in self.drawn
            if not (s_in and t_in) or e.key in self.cut:
                su = self.unit_of.get(e.source) if s_in else None
                if su is not None and su.group is not None and not t_in:
                    common = e.target in self._common(su)
                    if su.side == "output" and common:
                        member_out(e)
                    elif su.junction:
                        plans.append((e, "member-drop"))
                continue
            su, tu = self.unit_of[e.source], self.unit_of[e.target]
            if su is tu:
                continue
            how = self._kind(e)
            if how == "to-tip":
                if (e.source, tu.id) not in done:
                    done.add((e.source, tu.id))
                    plans.append((e, how))
                continue
            if how in ("member-out", "member-drop"):
                if how == "member-out":
                    member_out(e)
                else:
                    plans.append((e, how))
                if (su.id, e.target) not in done:
                    done.add((su.id, e.target))
                    plans.append((e, "from-tip" if how == "member-out" else "from-junction"))
                continue
            plans.append((e, "plain"))
        return plans

    def _stub_groups(self) -> list[Stub]:
        """The named stubs: one per end of a cut edge, with one line per other stage (section 11).

        At a source, the ``to`` lines name the targets. At a target, the ``from``
        lines name the sources. A shared input of an input-side brace ends at the
        tip. A cut output of an output-side brace or a junction leaves the tip.
        """
        stage = self._stage_index()
        out: dict[tuple[str, str], Stub] = {}

        def add(end: str, at: str, node: str, unit: Unit, other: NodeView, e: EdgeView) -> None:
            origin = node if at == "node" else unit.id
            stub = out.setdefault((end, origin), Stub(end, at, node, unit.id, origin))
            line = stub.lines.setdefault(stage.get(other.id, len(self.stage_groups)), [])
            if other.id not in [n.id for n in line]:
                line.append(other)
            stub.edges.append(e)

        for e in self._edges():
            s_in, t_in = e.source in self.drawn, e.target in self.drawn
            if not (s_in or t_in) or (s_in and t_in and e.key not in self.cut):
                continue
            if s_in:
                su = self.unit_of[e.source]
                at = "node"
                if su.group is not None and not t_in and e.target in self._common(su):
                    at = "tip" if su.side == "output" else "junction" if su.junction else "node"
                add("to", at, e.source if at == "node" else su.nodes[0], su,
                    self.model.node(e.target), e)  # fmt: skip
            if t_in:
                tu = self.unit_of[e.target]
                braced = tu.group is not None and tu.side == "input"
                at = "tip" if braced and self._shared_in(tu, e.source) else "node"
                add("from", at, e.target if at == "node" else tu.nodes[0], tu,
                    self.model.node(e.source), e)  # fmt: skip
        return list(out.values())

    def _draw_edges(self) -> None:
        """Protected lines first, then brace labels, signatures and stubs, then the other lines."""
        plans = self._plans()
        self.main_keys = {
            e.key for e, how in plans if any(self._main_key(x, how) for x in self._riding(e, how))
        }
        self.main_grid = None
        self.plain_out: dict[str, list[tuple[EdgeView, str]]] = {}
        for e, how in plans:
            if how == "plain" and not self._protected(e):
                self.plain_out.setdefault(e.source, []).append((e, how))
        self._ports(plans)
        self.rows = self._layer_rows()
        self._seed_lanes(plans)
        later: list[EdgeView] = []
        for e, how in plans:
            if how == "plain" and not self._protected(e):
                later.append(e)
            else:
                self._draw_plan(e, how, protected=True)
        self._draw_choice_labels()
        self._draw_signatures(plans)
        self._draw_stubs()
        for e in later:
            self._draw_plan(e, "plain", protected=False)

    def _ports(self, plans: list[tuple[EdgeView, str]]) -> None:
        """Spread the edges and the stub that share a top, side or bottom port, 12 px apart."""
        top_ports: dict[str, list[tuple[float, str]]] = {}
        side_ports: dict[str, list[tuple[float, str]]] = {}
        out_ports: dict[str, list[tuple[float, str]]] = {}
        for e, how in plans:
            if how in ("plain", "from-tip", "from-junction"):
                src = self._source_x(e, how)
                if self._enters_top(e, how):
                    top_ports.setdefault(e.target, []).append((src, e.key + how))
                else:
                    side = "right" if src > self.placed[e.target].x else "left"
                    side_ports.setdefault(f"{e.target}|{side}", []).append((src, e.key + how))
            if how == "plain":
                out_ports.setdefault(e.source, []).append((self.placed[e.target].x, e.key))
            elif how == "member-out":  # straight down to the brace, beside a member stub
                out_ports.setdefault(e.source, []).append((self.placed[e.source].x, e.key))
            elif how == "to-tip":
                tip = self.marks[self.unit_of[e.target].id].tip[0]
                out_ports.setdefault(e.source, []).append((tip, e.key))
        self.stub_left: set[str] = set()
        for st in self.stubs:
            if st.at != "node":
                continue
            if st.end == "to":  # on the side away from the drawn edges, if its lines fit there
                xs = [x for x, _ in out_ports.get(st.node, [])]
                at = self.placed[st.node].x
                width = max(ln.x + ln.width for ln in self._stub_lines(st)) + 18.0
                fits_left = at - width >= MARGIN
                fits_right = at + width <= self.width - MARGIN
                away = bool(xs) and sum(xs) / len(xs) > at + 1.0
                left = fits_left and (away or not fits_right)
                if left:
                    self.stub_left.add(st.id)
                out_ports.setdefault(st.node, []).append((-math.inf if left else math.inf, st.id))
            else:
                top_ports.setdefault(st.node, []).append((-math.inf, st.id))
        spans = {n: p.block.main_right - p.block.main_left for n, p in self.placed.items()}
        self.top_slots = _slots(top_ports, spans)
        self.side_slots = {
            (k.split("|")[0], key): off for (k, key), off in _slots(side_ports).items()
        }
        self.out_slots = _slots(out_ports, spans)
        plain = {e.key for e, how in plans if how == "plain"}
        for node, items in out_ports.items():
            if len(items) > 1 and all(key in plain for _, key in items):
                for _, key in items:  # edges from one source leave as one stem and branch
                    self.out_slots[(node, key)] = 0.0 if BUNDLE else self.out_slots[(node, key)]
        self.out_keys: dict[str, list[str]] = {}
        for node, key in self.out_slots:
            self.out_keys.setdefault(node, []).append(key)

    def _layer_rows(self) -> list[tuple[float, float, list[tuple[float, float]]]]:
        """Each layer: its top, its bottom and the free x ranges between its blocks."""
        rows: dict[int, list[Box]] = {}
        for u in self.units.values():
            for n in u.nodes:
                rows.setdefault(u.layer, []).append(self.placed[n].box.grown(4.0))
        lo, hi = MARGIN - 8.0, self.width - MARGIN + 8.0
        out: list[tuple[float, float, list[tuple[float, float]]]] = []
        for layer in sorted(rows):
            boxes = sorted(rows[layer], key=lambda b: (b.x, b.y))
            gaps: list[tuple[float, float]] = []
            x = lo
            for b in boxes:
                if b.x - x >= 8.0:
                    gaps.append((x, b.x))
                x = max(x, b.x2)
            if hi - x >= 8.0:
                gaps.append((x, hi))
            out.append((min(b.y for b in boxes), max(b.y2 for b in boxes), gaps))
        return out

    def _lane(self, x: float, y0: float, y1: float, key: str) -> None:
        self.lanes.append((Box(x - 0.5, min(y0, y1), 1.0, abs(y1 - y0)), key))
        self._rail(x, y0, y1, key)

    def _rail(self, x: float, y0: float, y1: float, key: str) -> None:
        """A vertical line that no other route may run along."""
        self.rails.append((Box(x - 2.5, min(y0, y1), 5.0, abs(y1 - y0)), key))

    def _seed_lanes(self, plans: list[tuple[EdgeView, str]]) -> None:
        """Where lines surely run: the vertical start and end of each edge and each stub arrow.

        Labels keep clear of them before the free edges are routed.
        """
        for e, how in plans:
            if how in ("plain", "to-tip"):
                x, y = self._out_point(e.source, e.key)
                self._lane(x, y, y + 30.0, e.key)
            if how in ("from-tip", "from-junction"):
                mark = self.marks[self.unit_of[e.source].id]
                x, y = mark.tip if how == "from-tip" else (mark.junction or mark.tip)
                self._lane(x, y, y + 30.0, e.key)
            if how in ("plain", "from-tip", "from-junction") and self._enters_top(e, how):
                tgt = self.placed[e.target]
                x = tgt.x + self.top_slots.get((e.target, e.key + how), 0.0)
                self._lane(x, tgt.top - 27.0, tgt.top - 3.0, e.key)
            if how == "to-tip":
                tip = self.marks[self.unit_of[e.target].id].tip
                self._lane(tip[0], tip[1] - 26.0, tip[1], e.key)
            if how == "member-out":
                x, y = self._out_point(e.source, e.key)
                base = self.marks[self.unit_of[e.source].id].base
                self._lane(x, y, base + 3.0, e.key)
            if how == "member-drop":
                src = self.placed[e.source]
                junction = self.marks[self.unit_of[e.source].id].junction
                if junction is not None:
                    self._lane(src.x, src.bottom + 2.0, junction[1] - CURVE, e.key)
        for st in self.stubs:
            x, y0, y1 = self._stub_arrow(st, 0.0)
            self._lane(x, y0, y1, st.id)

    def _shared_in(self, unit: Unit, source: str) -> bool:
        return all(source in self._sources(m) for m in unit.nodes)

    def _source_x(self, e: EdgeView, how: str) -> float:
        if how == "from-tip":
            return self.marks[self.unit_of[e.source].id].tip[0]
        if how == "from-junction":
            junction = self.marks[self.unit_of[e.source].id].junction
            return junction[0] if junction else self.placed[e.source].x
        return self.placed[e.source].x

    def _nearest_input(self, e: EdgeView) -> bool:
        """Whether ``e`` is the input of an operation off the main path that enters from the top.

        Of several inputs the one nearest the operation's column drops straight in. The
        others run down their own lane and enter from the side, so no two cross.
        """
        ins = [x for x in self._edges() if x.target == e.target and x.source in self.placed]
        if len(ins) < 2:
            return True
        x0 = self.placed[e.target].x
        near = min(ins, key=lambda x: (abs(self.placed[x.source].x - x0), x.key))
        return near.key == e.key

    def _enters_top(self, e: EdgeView, how: str) -> bool:
        target = self.unit_of[e.target]
        if target.group is not None:
            return True
        if not target.main:
            return how != "plain" or self._nearest_input(e)
        source = self.unit_of[e.source]
        if source.main or how in ("from-tip", "from-junction"):
            return True
        return abs(self._source_x(e, how) - self.placed[e.target].x) < 1.0

    def _style(self, tracks: Sequence[int]) -> tuple[str, float, int]:
        c, s = self.theme.colors, self.theme.strokes
        if 1 in tracks:
            return c.track, s.track, 1
        if 2 in tracks:
            return c.track, 1.0, 2
        return c.edge, s.edge, 0

    def _draw_plan(self, e: EdgeView, how: str, *, protected: bool) -> None:
        tracks = self._edge_tracks(e.key)
        src = self.placed[e.source]
        keys = [x.key for x in self._riding(e, how)]
        data = {"edge": " ".join(keys), "source": e.source, "target": e.target}
        g = self.canvas.group(role="edge", data=data)
        if how == "to-tip":
            unit = self.unit_of[e.target]
            mark = self.marks[unit.id]
            members = [m for m in unit.nodes if e.source in self._sources(m)]
            tracks = sorted(
                {t for k in self._keys(e.source, members) for t in self._edge_tracks(k)}
            )
            start = self._out_point(e.source, e.key)
            self._route(g, start, (mark.tip[0], mark.tip[1] - 1.0), tracks, arrow=False,
                        skip={e.source, *unit.nodes}, key=e.key, protected=True)  # fmt: skip
            return
        if how == "member-out":
            mark = self.marks[self.unit_of[e.source].id]
            x, y = self._out_point(e.source, e.key)
            self._line(g, [(x, y), (x, mark.base + 3.0)], self._tracks_of(keys), arrow=False,
                       key=e.key)  # fmt: skip
            return
        if how == "from-tip":
            unit = self.unit_of[e.source]
            mark = self.marks[unit.id]
            tracks = self._tracks_of(self._keys_out(unit, e.target))
            self._into(g, e, how, (mark.tip[0], mark.tip[1] + 1.0), tracks, skip=set(unit.nodes),
                       protected=True)  # fmt: skip
            return
        if how == "member-drop":
            mark = self.marks[self.unit_of[e.source].id]
            assert mark.junction is not None
            jx, jy = mark.junction
            yc = jy - CURVE
            x = src.x
            self._line(g, [(x, src.bottom + 2.0), (x, yc)], tracks, arrow=False, key=e.key)
            self._curve(g, (x, yc), (jx, jy), tracks, key=e.key)
            return
        if how == "from-junction":
            unit = self.unit_of[e.source]
            mark = self.marks[unit.id]
            assert mark.junction is not None
            tracks = self._tracks_of(self._keys_out(unit, e.target))
            self._into(g, e, how, mark.junction, tracks, skip=set(unit.nodes), protected=True)
            return
        start = self._out_point(e.source, e.key)
        self._into(g, e, how, start, tracks, skip={e.source}, protected=protected)

    def _riding(self, e: EdgeView, how: str) -> list[EdgeView]:
        """The edges a drawn line stands for. A member's line into its brace: all of them (M2)."""
        return self.member_edges.get(e.source, [e]) if how == "member-out" else [e]

    def _tracks_of(self, keys: Iterable[str]) -> list[int]:
        return sorted({t for k in keys for t in self._edge_tracks(k)})

    def _keys(self, source: str, members: Iterable[str]) -> list[str]:
        return [e.key for e in self._edges() if e.source == source and e.target in members]

    def _keys_out(self, unit: Unit, target: str) -> list[str]:
        return [e.key for e in self._edges() if e.source in unit.nodes and e.target == target]

    def _out_y(self, node_id: str) -> float:
        """Where the edges leave a node: under its block, or under its own signature line."""
        p = self.placed[node_id]
        return p.bottom + 2.0 + (SIG_BELOW if node_id in self.sig_below else 0.0)

    def _out_point(self, node_id: str, key: str | None = None) -> Point:
        p = self.placed[node_id]
        dx = self.out_slots.get((node_id, key), 0.0) if key else 0.0
        return (p.x + dx, self._out_y(node_id))

    def _into(
        self,
        g: Group,
        e: EdgeView,
        how: str,
        start: Point,
        tracks: list[int],
        skip: set[str],
        *,
        protected: bool,
    ) -> None:
        end, side = self._end_of(e, how, start)
        entry = (1.0 if end[0] > self.placed[e.target].x else -1.0) if side else 0.0
        self._route(g, start, end, tracks, arrow=True, skip=skip | {e.target}, side=side,
                    key=e.key, protected=protected, plain=how == "plain", entry=entry,
                    detour_stub=self.unit_of[e.target].main)  # fmt: skip

    def _end_of(self, e: EdgeView, how: str, start: Point) -> tuple[Point, bool]:
        """Where an edge ends: the top port, or a side port at the math mid-height (section 11).

        A side port sits 4 px outside the math line, the operator or object
        with its equation number. The lines below it never widen the port.
        """
        tgt = self.placed[e.target]
        if self._enters_top(e, how):
            dx = self.top_slots.get((e.target, e.key + how), 0.0)
            alone = sum(1 for k in self.top_slots if k[0] == e.target) == 1
            if alone and 0.5 < abs(start[0] - tgt.x) <= 2 * WIRE_LANE:
                dx = start[0] - tgt.x  # one input a lane off the column drops straight in
            return (tgt.x + dx, tgt.top - 3.0), False
        right = start[0] > tgt.x and self.unit_of[e.target].main
        lo, hi = self._math_row(e.target)
        main = tgt.block.lines[0]
        dy = self.side_slots.get((e.target, e.key + how), 0.0) / 2.0
        y = min(max(tgt.y - 5.0 + dy, tgt.y - main.ascent + 1.0), tgt.y + main.descent - 1.0)
        return (tgt.x + (hi + 4.0 if right else lo - 4.0), y), True

    def _math_row(self, node_id: str) -> tuple[float, float]:
        """Left and right end of a node's math line around its column, with its number."""
        lines = self.placed[node_id].block.lines
        row = [ln for ln in lines if ln.pieces and abs(ln.baseline) < 0.5]
        return min(ln.x for ln in row), max(ln.x + ln.width for ln in row)

    def _predicted(self, e: EdgeView) -> list[Point]:
        """The first 45 px of the direct route of a plain edge, before it is routed."""
        start = self._out_point(e.source, e.key)
        end, side = self._end_of(e, "plain", start)
        pts = [q for seg in _segments([start, end], side) for q in _samples(seg)]
        return [q for q in pts if q[1] < start[1] + 45.0]

    # ------------------------------------------------------------ routing

    def _route(
        self,
        g: Group,
        start: Point,
        end: Point,
        tracks: list[int],
        *,
        arrow: bool,
        skip: set[str],
        key: str,
        protected: bool,
        side: bool = False,
        plain: bool = False,
        entry: float = 0.0,
        detour_stub: bool = False,
    ) -> None:
        """Draw the first candidate route that crosses no block and no label.

        A route may cross another line but never runs along one. An edge off
        the main path with no clear route becomes a stub pair, once no label
        still waits for room. A protected edge takes the route with the fewest
        crossings, and labels are placed around it. ``entry`` is 1 for a side
        port on the right and -1 on the left: the route then arrives level
        from outside the port, so its arrowhead points at the node.
        """
        obstacles = [p.box.grown(3.0) for n, p in self.placed.items() if n not in skip]
        if not protected:
            # section 11: stub text is a label with 6 px of air, other texts keep 2 px
            obstacles += [b.grown(STUB_AIR if kind == "stub" else 2.0)
                          for b, kind in self.labels if kind in ("text", "stub")]  # fmt: skip
        # section 8: an edge of no member keeps 12 px from a brace and its tip
        braces = [b.grown(NEAR) for b, members in self.brace_boxes if not members & skip]
        obstacles += braces
        src_of = {e.key: e.source for e in self._edges()}
        rails = [_rect(b) for b, k in self.rails if k != key and src_of.get(k) != src_of.get(key)]
        rects = [_rect(b) for b in obstacles]
        best: list[Point] | None = None
        fewest, cheapest = math.inf, math.inf
        busy = len(self.drawn) > LARGE and not protected and self.stubs_mode != "none"
        for pts in self._candidates(start, end, side, obstacles):
            if entry:
                pts = _approached(pts, entry)
            hits = _hits(pts, rects, side, rails)
            if not protected and _jogs(pts) > 1:
                hits += 1  # a staircase is harder to follow than a named stub
            cost = _cost(pts)
            if not hits:
                cost += 120.0 * self._crossings(pts, side, key)  # a crossing costs a detour
            if (hits, cost) < (fewest, cheapest):
                best, fewest, cheapest = pts, hits, cost
            if hits == 0 and len(pts) <= 3 and cost < _cost([start, end]) + 60.0:
                break  # a simple clear route: no need to look further
        assert best is not None
        if busy and not fewest and self._crossings(best, side, key) > CROSSINGS:
            fewest = 1  # section 11: in a large flow a side line that crosses many is a stub
        if not protected and not fewest and side and detour_stub and len(best) > 2:
            fewest = 1  # a side entry that needs a detour is a stub: orthogonal wires stay short
        if not protected and not fewest and self._beside_main(best, side):
            fewest = 1  # section 11: a side line that runs along the main path is a stub
        # section 8: even a main path line never crosses a brace. It becomes a stub pair
        across = plain and protected and bool(braces)
        if across and _hits(best, [_rect(b) for b in braces], side):
            protected = False
        if fewest and not protected and not self.last and self.stubs_mode != "none":
            if not self.asked:  # decide once the labels have their room
                self.cut.add(key)
            self.retry = True
            return
        self._path(g, best, tracks, arrow=arrow, side=side, key=key)

    def _beside_main(self, points: list[Point], side: bool) -> bool:
        """Whether a route runs within 14 px of a main path line for more than 60 px (section 11).

        Main path lines are drawn before the side lines, so their samples are
        all known here. They are kept in a grid of 14 px cells per attempt.
        """
        if self.main_grid is None:
            self.main_grid = {}
            for key, _, samples in self.paths:
                if key in self.main_keys:
                    for x, y in samples:
                        cell = (int(x // BESIDE), int(y // BESIDE))
                        self.main_grid.setdefault(cell, []).append((x, y))
        if not self.main_grid:
            return False
        pts = [q for seg in _segments(points, side) for q in _samples(seg)]
        run = 0.0
        for a, b in itertools.pairwise(pts):
            cx, cy = int(b[0] // BESIDE), int(b[1] // BESIDE)
            close = any(
                math.hypot(x - b[0], y - b[1]) <= BESIDE
                for i in (-1, 0, 1)
                for j in (-1, 0, 1)
                for x, y in self.main_grid.get((cx + i, cy + j), ())
            )
            run = run + math.hypot(b[0] - a[0], b[1] - a[1]) if close else 0.0
            if run > BESIDE_RUN:
                return True
        return False

    def _main_key(self, e: EdgeView, how: str) -> bool:
        """Whether a drawn line is on the main path. A member stands for its group (section 11).

        Into a group whose brace lies below its members, only the edge into the
        member on the main path is on it. Out of a group, the member's own line
        is on it when the member is.
        """
        su, tu = self.unit_of.get(e.source), self.unit_of.get(e.target)
        if su is None or tu is None:  # a member's line to the brace of an output not drawn
            return (e.source, e.target) in self.main_nodes
        pair = (su.id, tu.id) in self.main_pairs
        if how == "plain" and tu.group is not None and tu.side == "output":
            return (e.source, e.target) in self.main_nodes
        if how in ("member-out", "member-drop"):
            return pair and e.source in self.model.main_path
        return pair

    def _crossings(self, points: list[Point], side: bool, key: str) -> int:
        """How many drawn lines a route crosses."""
        pts = [q for seg in _segments(points, side) for q in _samples(seg)]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        count = 0
        for other, box, samples in self.paths:
            if other == key or box.x > x1 or box.x2 < x0 or box.y > y1 or box.y2 < y0:
                continue
            count += _cross(pts, samples)
        return count

    def _candidates(
        self, start: Point, end: Point, side: bool, obstacles: list[Box]
    ) -> Iterator[list[Point]]:
        """Routes in the order a reader follows them best.

        The direct curve. A vertical drop first. The turn early, then down the
        target's column. One free column through every layer in between. A free
        gap per group of layers. A detour around each hit.
        """
        sx, sy = start
        ex, ey = end
        dy = ey - sy
        yield [start, end]
        if dy > 60.0:
            yield [start, (sx, sy + 34.0), end]
        if dy > 70.0:
            yield [start, (sx, ey - 40.0), end]
            if not side:
                yield [start, (ex, sy + 40.0), end]
        rows = _merged_rows([r for r in self.rows if r[0] > sy + 4.0 and r[1] < ey - 4.0])
        if rows:
            common = rows[0][2]
            for _, _, gaps in rows[1:]:
                common = _intersect(common, gaps)
            top, bot = rows[0][0], rows[-1][1]
            for want in ((sx + ex) / 2, sx, ex):
                x = _nearest_gap(common, want)
                if x is not None and top - 4.0 > sy + 6.0 and bot + 4.0 < ey - 6.0:
                    yield [start, (x, top - 4.0), (x, bot + 4.0), end]
            for aim in ("line", "source", "target"):
                pts: list[Point] = [start]
                for top, bot, gaps in rows:
                    t = ((top + bot) / 2 - sy) / max(dy, 1.0)
                    want = sx + (ex - sx) * t if aim == "line" else sx if aim == "source" else ex
                    x = _nearest_gap(gaps, want)
                    if x is None or top - 4.0 <= pts[-1][1] + 6.0:
                        break
                    pts += [(x, top - 4.0), (x, bot + 4.0)]
                else:
                    if pts[-1][1] < ey - 6.0:
                        yield [*pts, end]
        yield self._detour(start, end, side, obstacles)
        yield self._detour(start, end, side, obstacles, far=True)

    def _detour(
        self, start: Point, end: Point, side: bool, obstacles: list[Box], far: bool = False
    ) -> list[Point]:
        """Insert points beside each box that the route hits, in the nearer free column.

        ``far`` passes the first box on its other side, for when the nearer
        column runs along another line.
        """
        points = [start, end]
        for step in range(8):
            hit = _first_hit(points, obstacles, side)
            if hit is None:
                break
            index, box = hit
            a, b = points[index], points[index + 1]
            cx = (a[0] + b[0]) / 2
            left, right = box.x - WIRE_LANE - 8.0, box.x2 + WIRE_LANE + 8.0
            near = abs(cx - left) <= abs(cx - right)
            wx = left if near != (far and step == 0) else right
            inside = [x for x in (wx, right if wx == left else left)
                      if MARGIN - 8.0 <= x <= self.width - MARGIN + 8.0]  # fmt: skip
            wx = inside[0] if inside else min(max(wx, MARGIN), self.width - MARGIN)
            for candidate in inside:
                if not any(o.x <= candidate <= o.x2 and o.y < box.y2 and o.y2 > box.y
                           for o in obstacles):  # fmt: skip
                    wx = candidate
                    break
            top, bottom = max(box.y - 4.0, a[1] + 1.0), min(box.y2 + 4.0, b[1] - 1.0)
            if bottom <= top:
                break
            points[index + 1 : index + 1] = [(wx, top), (wx, bottom)]
        return points

    def _record(self, key: str, segments: Sequence[tuple[Point, Point, Point, Point]]) -> None:
        pts: list[Point] = []
        for seg in segments:
            pts += _samples(seg)
        if pts:
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            box = Box(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
            self.paths.append((key, box, pts))

    def _line(
        self, g: Group, points: list[Point], tracks: list[int], *, arrow: bool, key: str
    ) -> None:
        self._path(g, points, tracks, arrow=arrow, key=key)

    def _curve(self, g: Group, a: Point, b: Point, tracks: list[int], *, key: str) -> None:
        """The member curve into a junction: down, then across to the point."""
        ym = (a[1] + b[1]) / 2
        route = [a, (a[0], ym), (b[0], ym), b]
        self._stroke(g, orthogonal_path(route, 0.0)[0], tracks)
        self._record(key, [(p, p, q, q) for p, q in itertools.pairwise(clean_route(route))])

    def _stroke(self, g: Group, d: str, tracks: Sequence[int]) -> None:
        colour, width, kind = self._style(tracks)
        if kind == 2:
            g.path(d, stroke=colour, sw=4.0, cap=None)
            g.path(d, stroke=self.theme.colors.canvas, sw=2.0, cap=None)
        else:
            g.path(d, stroke=colour, sw=width, cap=None)
        if 1 in tracks and 2 in tracks:  # the second track 3.5 px to the side
            shifted = _shift_path(d, -3.5)
            g.path(shifted, stroke=colour, sw=4.0, cap=None)
            g.path(shifted, stroke=self.theme.colors.canvas, sw=2.0, cap=None)

    def _path(
        self,
        g: Group,
        points: list[Point],
        tracks: Sequence[int],
        *,
        arrow: bool,
        key: str,
        side: bool = False,
    ) -> None:
        colour, _, kind = self._style(tracks)
        head = (6.0, 4.8) if kind else (5.0, 3.8)
        segments = _segments(points, side)
        self._record(key, segments)
        for a, _, _, b in segments:
            if abs(a[0] - b[0]) < 0.5 and abs(a[1] - b[1]) > 8.0:
                self._rail(a[0], a[1], b[1], key)
        route = _orthogonal(points, side)
        if len(route) < 2:
            return
        tri: list[Point] = []
        if arrow:
            d, tip, angle = orthogonal_path(route, head[0])
            ux, uy = math.cos(angle), math.sin(angle)
            px, py = -uy, ux
            hw = head[1] / 2
            tri = [
                tip,
                (tip[0] - ux * head[0] + px * hw, tip[1] - uy * head[0] + py * hw),
                (tip[0] - ux * head[0] - px * hw, tip[1] - uy * head[0] - py * hw),
            ]
        else:
            d = orthogonal_path(route, 0.0)[0]
        self._stroke(g, d, tracks)
        if tri:
            g.polygon(tri, fill=colour)

    # ------------------------------------------------------------ labels

    def _free(self, box: Box, own: Iterable[str] = (), avoid: Sequence[Point] = ()) -> bool:
        """Whether a text at ``box`` keeps 4 px of air from every block, text, mark and line.

        Lanes whose key is in ``own`` belong to the text, such as the edge a
        signature captions. ``avoid`` holds points of lines not drawn yet.
        """
        return self._conflicts(box, own, avoid) == 0

    def _conflicts(
        self,
        box: Box,
        own: Iterable[str] = (),
        avoid: Sequence[Point] = (),
        skip: str = "",
        *,
        air: float = 2.0,
        mark: Box | None = None,
    ) -> int:
        """How many blocks, texts, marks and lines a text at ``box`` would touch.

        ``skip`` is a node whose block does not count, for a mark beside its math line.
        ``air`` is the room the text keeps from drawn lines that are not its own:
        2 px, 6 px for stub text (section 11). ``mark`` is a label box that does
        not count, for a word at its own brace.
        """
        mine = set(own)
        x0, y0, x1, y1 = box.x, box.y, box.x + box.w, box.y + box.h
        count = int(x0 < MARGIN - 0.5 or x1 > self.width - MARGIN + 0.5)
        ax0, ay0, ax1, ay1 = x0 - AIR, y0 - AIR, x1 + AIR, y1 + AIR
        if self.block_rects is None:  # the blocks of this attempt, as plain numbers
            self.block_rects = [(n, *_rect(p.box)) for n, p in self.placed.items()]
        for n, bx0, by0, bx1, by1 in self.block_rects:
            if n != skip and bx0 < ax1 and ax0 < bx1 and by0 < ay1 and ay0 < by1:
                count += 1
        for b in [*(b for b, _ in self.labels if b is not mark), *self.headings]:
            if b.x < ax1 and ax0 < b.x + b.w and b.y < ay1 and ay0 < b.y + b.h:
                count += 1
        nx0, ny0, nx1, ny1 = x0 - 2.0, y0 - 2.0, x1 + 2.0, y1 + 2.0
        for lane, key in self.lanes:
            if key not in mine and lane.x < nx1 and nx0 < lane.x + lane.w:
                count += lane.y < ny1 and ny0 < lane.y + lane.h
        for key, bbox, pts in self.paths:
            pad = 2.0 if key in mine else air
            px0, py0, px1, py1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
            if bbox.x - 1 < px1 and px0 < bbox.x + bbox.w + 1 and bbox.y - 1 < py1 \
                    and py0 < bbox.y + bbox.h + 1:  # fmt: skip
                count += any(px0 < x < px1 and py0 < y < py1 for x, y in pts)
        return count + any(nx0 < x < nx1 and ny0 < y < ny1 for x, y in avoid)

    def _clamp_x(self, x: float, width: float) -> float:
        return min(max(x, MARGIN), max(self.width - MARGIN - width, MARGIN))

    def _draw_signatures(self, plans: list[tuple[EdgeView, str]]) -> None:
        """One signature per operation on its out port, and one per member edge of a brace.

        A signature on its own line has no other place, so those come first.
        """
        jobs: list[tuple[bool, Callable[[], None]]] = []
        self.sig_side = {}

        def job(node_id: str, call: Callable[[], None]) -> None:
            jobs.append((node_id not in self.sig_below, call))

        for e, how in plans:
            src = self.placed[e.source]
            tracks = self._edge_tracks(e.key)
            if how == "member-drop":  # on the member's own edge, above the junction
                unit = self.unit_of[e.source]
                if len({self.grammar.signature(self.placed[m].node) for m in unit.nodes}) > 1:
                    job(e.source, partial(self._signature, src, src.x, src.x, src.bottom, tracks,
                                          edge=e.key, own={e.key}, steps=(0.0,),
                                          member=True))  # fmt: skip
            elif how == "plain" and src.node.is_data and self.placed[e.target].node.is_data:
                tgt = self.placed[e.target]
                change = edge_change(src.node, tgt.node, self.grammar.letters, self.grammar.carried)
                if change:
                    x = (self._out_point(e.source, e.key)[0] + tgt.x) / 2
                    bottom = (src.bottom + tgt.top) / 2 - 4.0 - SIG_DROP + 8.0
                    job(e.source, partial(self._signature, src, x, x, bottom, tracks, edge=e.key,
                                          own={e.key}, text=change))  # fmt: skip
        for unit in self.units.values():  # one signature below a junction
            mark = self.marks.get(unit.id)
            if not unit.junction or mark is None or mark.junction is None:
                continue
            sigs = {self.grammar.signature(self.placed[m].node) for m in unit.nodes}
            if len(sigs) != 1:
                continue
            keys = [e.key for e in self._edges() if e.source in unit.nodes]
            src = self.placed[unit.nodes[0]]
            jx, jy = mark.junction
            fake = Placed(src.node, src.block, jx, jy - src.block.bottom)
            own = set(keys) | {s.id for s in self.stubs if s.unit == unit.id}
            job(unit.id, partial(self._signature, fake, jx, jx, jy + 2.0, self._tracks_of(keys),
                                 edge=keys[0], own=own))  # fmt: skip
        plain = {e.key: e for e, how in plans if how == "plain"}
        members = {e.key for e, how in plans if how == "member-out"}  # end on their brace
        for node_id, keys in self.out_keys.items():  # one signature per operation
            p = self.placed[node_id]
            edges = [k for k in keys if k in plain or k in members]
            stub_edges = [e.key for s in self.stubs if s.id in keys for e in s.edges]
            if not p.node.is_op or not (edges or stub_edges):
                continue  # an edge into a brace carries none (section 5)
            xs = [p.x + self.out_slots[(node_id, k)] for k in keys]
            avoid = [q for k in edges if k in plain and not self._protected(plain[k])
                     for q in self._predicted(plain[k])]  # fmt: skip
            member = any(k in members for k in edges)  # its line ends on an output-side brace
            riders = [e.key for e in self.member_edges.get(node_id, [])] if member else []
            job(node_id, partial(self._signature, p, min(xs), max(xs), p.bottom,
                                 self._tracks_of([*edges, *riders, *stub_edges]),
                                 edge=(edges or stub_edges)[0],
                                 own=set(keys) | set(riders) | set(stub_edges),
                                 below=True, avoid=avoid, member=member))  # fmt: skip
        for _, call in sorted(jobs, key=lambda j: j[0]):  # stable: own lines first
            call()

    def _signature(
        self,
        src: Placed,
        lo: float,
        hi: float,
        bottom: float,
        tracks: Sequence[int],
        *,
        edge: str,
        own: set[str],
        text: str | None = None,
        below: bool = False,
        avoid: Sequence[Point] = (),
        steps: tuple[float, ...] | None = None,
        member: bool = False,
    ) -> None:
        """Place a signature right of its edges, else left, else on a line of its own (section 11).

        ``lo`` and ``hi`` are the outer edges at the port. A signature on its own
        line sits under the operation's last line, centred, and the edges leave
        under it. That takes room, so the figure is placed again. A ``member``
        signature sits on the line of a group member, inside the member's column
        span, so its nearest line is its own (M1). Above a brace it tries the left
        of its line first, right-aligned, so every member's reads the same way. On
        its own line it is centred on the column and moves only as far as the span
        asks. It never shares the gap between two member lines with the signature
        of the neighbour.
        """
        tex = text if text is not None else self.grammar.signature(src.node)
        tags = {k: v for k, v in self._track_tags().items() if v in tracks}
        piece = math_piece(tex, BODY, colour="muted", letters=True, issues=self.issues,
                           where=f"edge {edge!r}: ")  # fmt: skip
        w, asc, desc = piece.width, max(piece.ascent, 9.0), max(piece.descent, 3.0)
        node_id = src.node.id
        y = bottom + SIG_DROP
        span = self._column_span(node_id) if member else None
        if below and node_id in self.sig_below:
            yy = src.bottom + SIG_LINE
            if span is not None:
                spots = [(self._own_line(node_id, w), yy)]
            else:
                xs = [src.x - w / 2, src.x - w + 12.0, src.x - 12.0]  # centred, then by its edge
                spots = [(self._clamp_x(x, w), yy) for x in xs]
            sides = ["below"] * len(spots)
        else:
            # right, then left, then lower along the edge, where it still runs alone
            if steps is None:
                steps = (0.0, 15.0, 30.0) if text is None else (0.0, -15.0, 15.0)
            order = [("right", hi + SIG_SIDE), ("left", lo - SIG_SIDE - w)]
            if member and below:  # a member above its brace: left of its line first (M1)
                order.reverse()
            spots = [(x, y + dy) for dy in steps for _, x in order]
            sides = [side for _ in steps for side, _ in order]
        banned = self._shared_gap(node_id) if member else set()
        fits = [i for i, (x, _) in enumerate(spots) if sides[i] == "below" or _within(x, w, span)]
        allowed = [i for i in fits if sides[i] not in banned] or fits
        if not allowed and not below:  # no line of its own to go to: as before the span
            allowed = [i for i, s in enumerate(sides) if s not in banned] or list(range(len(spots)))
        scores: dict[int, int] = {}
        chosen = None
        for i in allowed:  # the first free spot
            x, yy = spots[i]
            scores[i] = self._conflicts(Box(x, yy - asc, w, asc + desc), own, avoid)
            if scores[i] == 0:
                chosen = i
                break
        if chosen is None:
            if below and node_id not in self.sig_below and not self.final:
                self.sig_below.add(node_id)
                self.retry = self.asked = True
            elif allowed and not self.final and self.room_below.get(node_id, 0.0) < 2 * STUB_LINE:
                self.room_below[node_id] = self.room_below.get(node_id, 0.0) + STUB_LINE
                self.retry = self.asked = True
            pool = allowed or list(range(len(spots)))
            for i in pool:
                if i not in scores:
                    x, yy = spots[i]
                    scores[i] = self._conflicts(Box(x, yy - asc, w, asc + desc), own, avoid)
            chosen = min(pool, key=lambda i: (scores[i], i))
        if member:
            self.sig_side[node_id] = sides[chosen]
        x, yy = spots[chosen]
        if scores[chosen]:
            x = self._clamp_x(x, w)
        g = self.canvas.group(role="signature", data={"edge": edge})
        draw_line(g, Line((piece,), 0.0, 0.0, "signature"), x, yy, self.theme, tags)
        self.labels.append((Box(x, yy - asc, w, asc + desc), "text"))

    def _shared_gap(self, node_id: str) -> set[str]:
        """The sides where a member's signature would share a gap with its neighbour's.

        The gap between two member lines holds one signature at most, so each
        signature reads as the caption of one line. A signature on its own line
        under a block takes no gap.
        """
        unit = self.unit_of.get(node_id)
        if unit is None or unit.group is None or node_id not in unit.nodes:
            return set()
        k = unit.nodes.index(node_id)
        out: set[str] = set()
        if k > 0 and self.sig_side.get(unit.nodes[k - 1]) == "right":
            out.add("left")
        if k + 1 < len(unit.nodes) and self.sig_side.get(unit.nodes[k + 1]) == "left":
            out.add("right")
        return out

    # ------------------------------------------------------------ stubs

    def _stage_tag(self, node_id: str) -> str:
        for g in self.stage_groups:
            if node_id in g.members:
                if is_document(getattr(self.model, "plan", None)):
                    return g.tag or g.label or g.id  # the stage title, never ``group_3``
                return g.tag or g.id
        return ""

    def _symbol(self, node: NodeView) -> str | None:
        if node.is_op:
            return self.grammar.operator(node)
        return object_tex(node)

    def _stub_arrow(self, st: Stub, extra: float) -> tuple[float, float, float]:
        """The x and the two ends of a stub arrow, ``extra`` px longer than 24 px."""
        if st.end == "to":
            if st.at == "node":
                x, y = self._out_point(st.node, st.id)
            else:
                mark = self.marks[st.unit]
                point = mark.tip if st.at == "tip" else (mark.junction or mark.tip)
                x, y = point[0], point[1] + 1.0
            return x, y, y + STUB + extra
        if st.at == "node":
            tgt = self.placed[st.node]
            x, y = tgt.x + self.top_slots.get((st.node, st.id), 0.0), tgt.top - 3.0
        else:
            tip = self.marks[st.unit].tip
            x, y = tip[0], tip[1] - 1.0
        return x, y - STUB - extra, y

    def _shared_symbols(self) -> dict[str, int]:
        """How many nodes of the flow print each symbol."""
        if not hasattr(self, "symbol_count"):
            self.symbol_count: dict[str, int] = {}
            for node in self.model.nodes:
                symbol = self._symbol(node)
                if symbol is not None:
                    self.symbol_count[symbol] = self.symbol_count.get(symbol, 0) + 1
        return self.symbol_count

    def _stub_items(self, nodes: Sequence[NodeView]) -> list[tuple[str | None, str, str, str]]:
        """The named ends of one stub line: ``(symbol, kind word, name, node id)`` (section 11).

        A line never merges two ends. Every member of one group is the group's
        label, with no node id. An end whose symbol another node of the flow
        shares adds its kind word, in the caption style, so ``Σ_r`` never stands
        for two operations. An end without a symbol is its short label.
        """
        ids = [n.id for n in nodes]
        by_id = {n.id: n for n in nodes}
        named: dict[str, str] = {}  # first member id: the group label
        covered: set[str] = set()
        for group in self.model.groups:
            members = [m for m in group.members if m in by_id]
            whole = len(group.members) > 1 and len(members) == len(group.members)
            if group.kind in ("one_of", "each_of") and whole and not covered & set(members):
                label = group.label or group.id  # a choice: the words at its brace tip
                named[min(members, key=ids.index)] = (
                    f"one of {label}" if group.kind == "one_of" else label
                )
                covered |= set(members)
        rows: list[tuple[str | None, NodeView | None, str]] = []
        for node_id in ids:
            if node_id in named:
                rows.append((None, None, named[node_id]))
            elif node_id not in covered:
                node = by_id[node_id]
                symbol = self._symbol(node)
                if symbol is not None and self._words(symbol):
                    symbol = None
                rows.append((symbol, node, symbol or node.short))
        count: dict[str, int] = {}
        for _, _, name in rows:
            count[name] = count.get(name, 0) + 1
        for symbol, _, name in rows:  # a symbol that two nodes of the flow share is no name
            if symbol is not None and self._shared_symbols().get(symbol, 0) > 1:
                count[name] = max(count[name], 2)
        out: list[tuple[str | None, str, str, str]] = []
        for symbol, end, name in rows:
            own = end.id if end is not None else ""
            if count[name] > 1 and end is not None:
                if symbol is not None:  # one symbol, two ends: the kind word tells them apart
                    out.append((symbol, end.short, name, own))
                else:
                    out.append((None, "", f"{end.short} ({end.id})", own))
            else:
                out.append((symbol, "", name, own))
        return out

    def _stub_lines(self, st: Stub) -> list[Line]:
        """``to`` or ``from``, the ends of the edges, ``in``, the stage. One line per stage.

        A line wider than a node block wraps. Its next line starts under the
        first symbol. A node outside every stage prints no ``in``.
        """
        room = min(MAX_TEXT, self.width - 2 * MARGIN)
        key = (st.id, tuple(e.key for e in st.edges), round(room))
        if key in self.stub_cache:
            return self.stub_cache[key]
        out: list[Line] = []
        words = partial(text_piece, family=self.label_family, exact=True)
        for index in sorted(st.lines):
            for joint, nodes in self._stub_runs(st.lines[index]):
                pieces: list[Piece] = []
                items = self._stub_items(nodes)
                for i, (symbol, kind, name, _) in enumerate(items):
                    last = i == len(items) - 1
                    comma = "," if joint and not last else ""
                    glue = bool(pieces) and not joint  # an item never leaves its "or"
                    if symbol is not None and kind:
                        one = math_piece(symbol, FORMULA, colour="muted")
                        pieces.append(replace(one, glue=glue))
                        pieces.append(replace(words(kind + comma, CAPTION), glue=True))
                    elif symbol is not None:
                        one = math_piece(symbol + comma, FORMULA, colour="muted")
                        pieces.append(replace(one, glue=glue))
                    else:
                        pieces.append(replace(words(name + comma, BODY), glue=glue))
                    if not joint and not last:  # alternatives of one choice (section 11)
                        pieces.append(words("or", BODY))
                tag = self._stage_tag(nodes[0].id)
                if tag:
                    pieces.append(words("in", BODY))
                    pieces.append(words(tag, BODY, weight=600, colour="ink"))
                out += self._flowed(words(st.end, BODY), pieces, room)
        self.stub_cache[key] = out
        return out

    def _stub_runs(self, nodes: Sequence[NodeView]) -> list[tuple[bool, list[NodeView]]]:
        """The ends of one stage, one line each: the joint ends, then the members of each choice.

        One line never mixes the two (section 11). ``True`` marks the joint ends,
        joined by commas. The members of one ``one_of`` group are alternatives,
        joined by ``or``.
        """
        joint: list[NodeView] = []
        choices: dict[str, list[NodeView]] = {}
        for node in nodes:
            group = next(iter(self.model.groups_of(node.id, "one_of")), None)
            if group is None:
                joint.append(node)
            else:
                choices.setdefault(group.id, []).append(node)
        runs = [(True, joint)] if joint else []
        return runs + [(False, members) for members in choices.values()]

    def _flowed(self, word: Piece, pieces: Sequence[Piece], room: float) -> list[Line]:
        """Pieces after ``to`` or ``from`` in lines of ``room`` px, the next under the first symbol.

        A line never breaks before a glued piece: a kind word after its symbol,
        an alternative after its ``or``. Two words are one word space apart, so
        ``sum per n in e`` never reads as a double space. Notation keeps 4 px.
        """
        seq = [word, *pieces]
        seq = [
            replace(p, space=SPACE * p.size) if p.kind == q.kind == "text" else p
            for p, q in itertools.pairwise(seq)
        ] + seq[-1:]
        word, pieces = seq[0], seq[1:]
        out: list[Line] = []
        indent = word.width + 4.0
        row: list[Piece] = [word]
        x = word.width
        for piece in pieces:
            step = 4.0 if row[-1].space is None else row[-1].space
            if len(row) > 1 and not piece.glue and x + step + piece.width > room:
                out.append(Line(tuple(row), 0.0, 0.0 if row[0] is word else indent, "stub"))
                row, x = [piece], indent + piece.width
            else:
                row.append(piece)
                x += step + piece.width
        out.append(Line(tuple(row), 0.0, 0.0 if row[0] is word else indent, "stub"))
        return out

    def _draw_stubs(self) -> None:
        """Each stub: a 24 px arrow and its lines where they keep clear (section 11).

        The lines sit beside the arrow, else under its head (over its start for
        ``from``), with the arrow up to 45 px longer. A stub with no free place
        asks for room and the figure is placed again.
        """
        for st in self.stubs:
            self.stubbed = True
            tracks = self._tracks_of(e.key for e in st.edges)
            tags = {k: v for k, v in self._track_tags().items() if v in tracks}
            data = {"edge": " ".join(dict.fromkeys(e.key for e in st.edges)), "stub": st.end,
                    "source" if st.end == "to" else "target": st.node}  # fmt: skip
            g = self.canvas.group(role="edge", data=data)
            lines = self._stub_lines(st)
            width = max(line.x + line.width for line in lines)
            asc = max(max(line.ascent for line in lines), 0.86 * BODY)
            desc = max(max(line.descent for line in lines), 0.29 * BODY)
            steps = _pitches(lines)
            span = sum(steps)
            height = span + asc + desc
            size = (width, asc, height, span)
            own = {st.id, *(e.key for e in st.edges)}
            sides = ["right", "left"] if st.end == "to" else ["left", "right"]
            if st.id in self.stub_left:
                sides.reverse()
            sides.append("under")
            avoid = [q for e, _ in self.plain_out.get(st.node, []) for q in self._predicted(e)]
            spots: list[tuple[float, str, Box]] = []
            braces = [b.grown(NEAR) for b, members in self.brace_boxes
                      if st.at == "node" or st.unit not in self.marks
                      or members != frozenset(self.units[st.unit].nodes)]  # fmt: skip
            for extra in (0.0, 15.0, 30.0, 45.0):
                x, y0, y1 = self._stub_arrow(st, extra)
                arrow = Box(x - 1.0, y0, 2.0, y1 - y0)
                if any(b.overlaps(arrow) for b, kind in self.labels if kind in ("text", "stub")):
                    continue
                if any(b.overlaps(arrow) for b in braces):  # section 8: never across a brace
                    continue
                for side in sides:
                    spots.append((extra, side, self._stub_box(st, side, (x, y0, y1), size)))
            lines_of = avoid if st.end == "to" else []
            hard: list[int] = []
            chosen = None
            for spot in spots:  # the first spot clear of drawn things and of the own edges
                hard.append(self._conflicts(spot[2], own, air=STUB_AIR))
                if hard[-1] == 0 and not _touches(spot[2], lines_of):
                    chosen = spot
                    break
            if chosen is None:
                rooms = self.room_below if st.end == "to" else self.room_above
                op = st.end == "to" and st.at == "node" and self.placed[st.node].node.is_op
                if not self.final and op and st.node not in self.sig_below:
                    self.sig_below.add(st.node)  # its signature leaves the sides to the stub
                    self.retry = self.asked = True
                elif not self.final and rooms.get(st.origin, 0.0) < 2 * STUB_LINE:
                    rooms[st.origin] = rooms.get(st.origin, 0.0) + STUB_LINE
                    self.retry = self.asked = True
                if 0 in hard:  # clear of every drawn thing: the own edges route around it
                    chosen = spots[hard.index(0)]
                elif spots:
                    extra, side, box = spots[hard.index(min(hard))]
                    chosen = (extra, side, replace(box, x=self._clamp_x(box.x, box.w)))
                else:
                    x, y0, y1 = self._stub_arrow(st, 0.0)
                    chosen = (0.0, sides[0], self._stub_box(st, sides[0], (x, y0, y1), size))
            extra, side, box = chosen
            x, y0, y1 = self._stub_arrow(st, extra)
            head = st.end == "to" or st.at == "node"
            self._path(g, [(x, y0), (x, y1)], tracks, arrow=head, key=st.id)
            first = box.y + asc
            for i, line in enumerate(lines):
                lx = box.x2 - line.width if side == "left" else box.x + line.x
                draw_line(g, line, lx, first + sum(steps[:i]), self.theme, tags)
            self.labels.append((box, "stub"))

    def _stub_box(
        self,
        st: Stub,
        side: str,
        arrow: tuple[float, float, float],
        size: tuple[float, float, float, float],
    ) -> Box:
        """The box of a stub's lines: beside the arrow, or past its far end.

        ``arrow`` is the x and the two ends. ``size`` is the width, the ascent of
        the first line, the height of all lines and the span of their baselines.
        """
        x, y0, y1 = arrow
        width, asc, height, span = size
        if side == "under":
            top = y1 + 3.0 if st.end == "to" else y0 - 3.0 - height
            return Box(self._clamp_x(x - 8.0, width), top, width, height)
        # to: the first line beside the arrowhead. from: the last line beside the start.
        top = y1 + 2.0 - asc if st.end == "to" else y0 + 4.0 - span - asc
        left = x + 6.0 if side == "right" else x - 6.0 - width
        return Box(left, top, width, height)

    # ------------------------------------------------------------ tags

    def _draw_tags(self) -> None:
        if not self.tracks:
            return
        c = self.theme.colors
        for number, track in enumerate(self.tracks, 1):
            places: list[str] = [n for n in track.starts if n in self.placed]
            for node in self.model.nodes:
                if node.id not in self.placed or node.id in places:
                    continue
                outs = [e for e in self._edges() if e.source == node.id and e.key in track.edges]
                ins = [e for e in self._edges() if e.target == node.id and e.key in track.edges]
                ins = [e for e in ins if self.unit_of.get(e.source) is None
                       or self.unit_of[e.source].group is None]  # fmt: skip
                if (len(outs) > 1 and not self._alternatives(outs)) or len(ins) > 1:
                    places.append(node.id)
            for node_id in places:
                p = self.placed[node_id]
                b = p.block
                spots = [  # under the start, left of its first edge, else beside the math line
                    (p.x - 6.0 - TAG, p.bottom + 3.0),
                    (p.x + 6.0, p.bottom + 3.0),
                    (p.x + b.main_left - 6.0 - TAG, p.y - TAG + 2.0),
                    (p.x + b.main_right + 6.0, p.y - TAG + 2.0),
                ]
                boxes = [Box(x, y, TAG, TAG) for x, y in spots]
                # beside the math line the node's own block is free: its lines lie below
                scores = [self._conflicts(box, skip=node_id if k > 1 else "")
                          for k, box in enumerate(boxes)]  # fmt: skip
                x, y = spots[scores.index(min(scores))]
                self.labels.append((Box(x, y, TAG, TAG), "text"))
                g = self.canvas.group(role="tag", data={"track": track.id})
                g.rect(x, y, TAG, TAG, fill=c.card, stroke=c.track, sw=1.25)
                g.text(x + TAG / 2, y + 10.5, str(number), size=CAPTION, fill=c.ink,
                       family="mono", weight=600, anchor="middle")  # fmt: skip

    def _alternatives(self, edges: list[EdgeView]) -> bool:
        units = {self.unit_of[e.target].id for e in edges if e.target in self.unit_of}
        return len(units) == 1

    # ------------------------------------------------------------ definitions

    def _rule(self, y: float) -> None:
        self.scene.line(MARGIN, y, self.width - MARGIN, y, stroke=self.theme.colors.hair,
                        sw=self.theme.strokes.hair)  # fmt: skip

    def _definitions(self, y: float) -> float:
        if not self.definitions:
            return y
        c = self.theme.colors
        self._rule(y - 16.0)
        g = self.scene.group(role="definitions")
        g.text(MARGIN, y + 4.0, "definitions", size=BODY, fill=c.ink, family=self.label_family,
               italic=True)  # fmt: skip
        y += 36.0
        tags = self._track_tags()
        lefts: list[float] = []
        for d in self.definitions:
            sides = [d.lhs] if d.kind != "lines" else [r.lhs or "" for r in d.rows]
            lefts += [math_piece(s, SYMBOL).width for s in sides if s]
        xe = MARGIN + max(lefts, default=0.0) + 12.0
        right = self.width - MARGIN
        cond = self.width - COND
        for k, d in enumerate(self.definitions):
            if k:
                y += DEF_GAP
            sources = [d.lhs, *(r.rhs for r in d.rows), *(r.lhs or "" for r in d.rows)]
            letters: set[str] = set()
            for s in sources:
                letters |= script_tags(s) | {t for t in tags if t in s}
            on = bool(self.tracks) and any(t in letters for t in tags)
            colour: Colour = "ink" if (on or not self.tracks) else "muted"
            use = tags if on else {}
            # design: open. A condition wider than the column at W - 190 cannot break
            # inside its braces, so the column of that definition moves left until it fits.
            whens = [r.when for r in d.rows if r.when and is_notation(r.when)]
            widest = max((math_piece(w, FORMULA).width for w in whens), default=0.0)
            y = self._definition(g, d, y, xe, min(cond, right - 34.0 - widest), right, colour, use)
            for i, note in enumerate(d.notes):
                y += (26.0 if d.kind == "cases" else 24.0) if i == 0 else 20.0
                pieces = inline(note, BODY, FORMULA, family=self.label_family,
                                issues=self.issues, where=f"notes of {d.nodes[0]!r}: ")  # fmt: skip
                clear = self.flow_bottom + 3.0 if i else None
                y = self._flow(g, pieces, xe + 18.0, right, y, 20.0, use, clear=clear)
        return y + 34.0

    def _definition(
        self,
        g: Group,
        d: Definition,
        y: float,
        xe: float,
        cond: float,
        right: float,
        colour: Colour,
        tags: Mapping[str, int],
    ) -> float:
        """Draw one definition with its rows aligned at ``=``. Return the last baseline."""
        c = self.theme.colors

        def where(node: str) -> str:
            return f"formula of {node!r}: "

        def number(text: str | None, yy: float) -> None:
            if text:
                g.text(right, yy, text, size=CAPTION, fill=c.muted, family=self.label_family,
                       anchor="end")  # fmt: skip

        def condition(text: str | None, yy: float, node: str) -> float:
            """Draw a condition. Words wrap, never cut (section 7). Return the last baseline."""
            if not text:
                return yy
            if is_notation(text):
                piece = math_piece(text, FORMULA, colour="muted", issues=self.issues,
                                   where=where(node))  # fmt: skip
                draw_line(g, Line((piece,), 0.0, 0.0, "when"), cond, yy, self.theme)
                return yy
            lines = wrap(text, right - cond - 34.0, BODY, self.label_family) or [text]
            for k, part in enumerate(lines):
                g.text(cond, yy + k * 15.0, part, size=BODY, fill=c.muted,
                       family=self.label_family, italic=True)  # fmt: skip
            return yy + (len(lines) - 1) * 15.0

        def lhs_at(source: str, yy: float, node: str) -> None:
            if not source:
                return
            lp = math_piece(source, SYMBOL, colour=colour, issues=self.issues, where=where(node))
            draw_line(g, Line((lp,), 0.0, 0.0, "lhs"), xe - 6.0 - lp.width, yy, self.theme, tags)
            eqp = math_piece("=", SYMBOL, colour=colour)
            draw_line(g, Line((eqp,), 0.0, 0.0, "eq"), xe, yy, self.theme)

        def rhs_at(source: str, x: float, yy: float, limit: float, node: str) -> float:
            lines = self._fit_math(source, SYMBOL, colour, limit - x, xe + SYMBOL, limit,
                                   where(node))  # fmt: skip
            for i, piece in enumerate(lines):
                at = x if i == 0 else xe + SYMBOL
                draw_line(g, Line((piece,), 0.0, 0.0, "rhs"), at, yy + i * 24.0, self.theme, tags)
            return yy + (len(lines) - 1) * 24.0

        node = d.nodes[0]
        if d.kind in ("line", "lines"):
            for i, row in enumerate(d.rows):
                if i:
                    y += 30.0
                lhs_at((row.lhs or "") if d.kind == "lines" else d.lhs, y, row.node or node)
                number(row.number, y)
                y = rhs_at(row.rhs, xe + 18.0, y, right - 40.0, row.node or node)
            return y
        rows_y: list[float] = []
        yy = y
        tops: list[float] = []
        for i, row in enumerate(d.rows):
            if i:
                yy += CASE_ROW
            tops.append(yy)
            limit = cond - 12.0 if row.when else right - 40.0
            last = condition(row.when, yy, row.node or node)
            number(row.number, yy)
            yy = max(rhs_at(row.rhs, xe + 34.0, yy, limit, row.node or node), last)
            rows_y.append(yy)
        lhs_at(d.lhs, (tops[0] + rows_y[-1]) / 2, node)
        stroke = c.ink if colour == "ink" else c.muted
        bx = xe + 28.0
        brace = g.group(role="cases")
        _brace(brace, bx, y - 15.0, bx, rows_y[-1] + 9.0, 7.0, -1.0, stroke,
               self.theme.strokes.op, None, vertical=True)  # fmt: skip
        return rows_y[-1]

    def _fit_math(
        self,
        source: str,
        size: float,
        colour: Colour,
        room: float,
        indent: float,
        limit: float,
        where: str,
    ) -> list[Piece]:
        """Break a formula that is wider than ``room`` (section 7, line breaking).

        At a top-level relation first, then at a top-level binary operator. The
        continuation starts with the operator. Text that is not notation wraps
        between words.
        """
        piece = math_piece(source, size, colour=colour, issues=self.issues, where=where)
        if piece.width <= room:
            return [piece]
        made = piece.formula
        if made is None or made.box is None:
            parts = wrap(source, max(limit - indent, 80.0), size, "mono")
            out = []
            for part in parts:
                width = text_width(part, size, "mono")
                fake = replace(made, source=part, width=width) if made else None
                out.append(replace(piece, width=width, source=part, formula=fake))
            return out
        cuts = _breaks(source)
        best = None
        for cut in cuts:
            head = math_piece(source[:cut], size, colour=colour)
            if head.width <= room:
                best = cut
        if best is None:
            best = cuts[0] if cuts else None
        if best is None:
            return [piece]
        head = math_piece(source[:best], size, colour=colour)
        rest = self._fit_math(source[best:].strip(), size, colour, limit - indent, indent, limit,
                              where)  # fmt: skip
        return [head, *rest]

    def _flow(
        self,
        g: Group,
        pieces: Sequence[Piece],
        x0: float,
        x_max: float,
        y: float,
        step: float,
        tags: Mapping[str, int] | None = None,
        clear: float | None = None,
    ) -> float:
        """Write pieces from ``x0``, wrapping between words at ``x_max``. Return the last baseline.

        ``clear`` is the lowest y that the first line may reach up to. Lines step
        down by ``step``, more when tall notation needs it. ``self.flow_bottom``
        is then the lowest point of the last line.

        Text is split into words to find the breaks. The words of one line that
        share a style are drawn as one text again.
        """
        tokens: list[Piece] = []
        room = max(x_max - x0, 40.0)
        for p in pieces:
            start = len(tokens)
            if p.kind == "text" and not p.source:
                tokens.append(p)  # a spacer between groups
            elif p.kind == "text":
                words = [
                    part
                    for w in p.source.split()
                    for part in (wrap(w, room, p.size, p.family, p.weight) or [w])
                ]
                short = p.width < 120.0  # a short run, such as "first in", stays whole
                tokens += [
                    text_piece(w, p.size, family=p.family, italic=p.italic, weight=p.weight,
                               colour=p.colour)
                    for w in words
                ]  # fmt: skip
                if short:
                    tokens[start + 1 :] = [replace(t, glue=True) for t in tokens[start + 1 :]]
            else:
                tokens.append(p)
            if p.glue and len(tokens) > start:
                tokens[start] = replace(tokens[start], glue=True)

        def gap(a: Piece | None, b: Piece) -> float:
            if a is None:
                return 0.0
            if a.kind == "text" and b.kind == "text" and a.source and b.source:
                return text_width(" ", b.size, b.family)
            return 4.0

        units: list[list[Piece]] = []
        for t in tokens:
            if t.glue and units:
                units[-1].append(t)
            else:
                units.append([t])
        lines: list[list[Piece]] = [[]]
        x = x0
        for unit in units:
            current = lines[-1]
            if not current and all(not t.source for t in unit):
                continue  # no spacer at the start of a line
            last = current[-1] if current else None
            width = sum(t.width for t in unit) + sum(gap(a, b) for a, b in itertools.pairwise(unit))
            if current and x + gap(last, unit[0]) + width > x_max:
                lines.append(list(unit))
                x = x0 + width
                continue
            x += gap(last, unit[0]) + width
            current.extend(unit)
        above: Line | None = None
        y -= step
        for line in lines:
            merged: list[Piece] = []
            for t in line:
                if not merged and not t.source:
                    continue
                last = merged[-1] if merged else None
                if (
                    last is not None
                    and last.kind == "text"
                    and t.kind == "text"
                    and bool(last.source)
                    and bool(t.source)
                    and (last.italic, last.weight, last.colour, last.family)
                    == (t.italic, t.weight, t.colour, t.family)
                ):
                    merged[-1] = replace(
                        t,
                        source=f"{last.source} {t.source}",
                        width=text_width(f"{last.source} {t.source}", t.size, t.family, t.weight),
                    )
                else:
                    merged.append(t)
            row = Line(tuple(merged), 0.0, 0.0, "flow")
            if above is None:
                y = max(y + step, (clear if clear is not None else -math.inf) + row.ascent)
            else:
                y += max(step, above.descent + row.ascent + 3.0)
            draw_line(g, row, x0, y, self.theme, tags)
            above = row
        self.flow_bottom = y + (above.descent if above is not None else 0.0)
        return y

    # ------------------------------------------------------------ where

    def _where_dims(self) -> list[str]:
        names: list[str] = []
        for node in self.model.nodes:
            if node.id not in self.drawn:
                continue
            for d in [*(node.dims or ()), *(node.input_dims or ())]:
                if d.name not in names:
                    names.append(d.name)
        order = {d.name: i for i, d in enumerate(self.model.dims)}
        return sorted(names, key=lambda n: order.get(n, len(order)))

    def _first_in(self) -> dict[str, list[Piece]]:
        """For each index an operation adds: the symbols of the nodes where it first appears."""
        out: dict[str, list[Piece]] = {}
        for name, nodes in self.grammar.first_in().items():
            pieces: list[Piece] = []
            for node_id in dict.fromkeys(nodes):
                node = self.model.node(node_id)
                symbol = object_tex(node) if not node.is_op else self.grammar.operator(node)
                if symbol and not self._words(symbol):
                    pieces.append(math_piece(symbol, FORMULA, colour="muted"))
                else:
                    pieces.append(text_piece(node.short, BODY, family=self.label_family))
            out[name] = pieces
        return out

    def _where(self, y: float) -> float:
        c = self.theme.colors
        self._rule(y - 16.0)
        g = self.scene.group(role="where")
        g.text(MARGIN, y + 4.0, "where", size=BODY, fill=c.ink, family=self.label_family,
               italic=True)  # fmt: skip
        if self.full:
            return self._where_table(g, y)
        return self._where_minimal(g, y + 4.0)

    def _where_minimal(self, g: Group, y: float) -> float:
        tags = self._track_tags()
        names = self._where_dims()
        lettered = [n for n in names if n in self.grammar.letters]
        carried = [n for n in names if n not in self.grammar.letters]
        first = self._first_in()
        x0 = MARGIN + 70.0
        right = self.width - MARGIN
        roles = list(dict.fromkeys(self.grammar.letters[n].role for n in lettered))
        roles.sort(key=lambda r: ROLES.index(r) if r in ROLES else len(ROLES))
        groups: list[list[Piece]] = []
        for role in roles:
            word = role + (", inferred" if role_inferred(role, list(self.model.dims)) else "")
            pieces = [text_piece(word, BODY, family=self.label_family, italic=True)]
            for k, name in enumerate([n for n in lettered if self.grammar.letters[n].role == role]):
                letter = math_piece(self.grammar.letters[name].tex, FORMULA, letters=True)
                pieces.append(replace(letter, glue=k == 0))
                pieces.append(
                    replace(text_piece(name, BODY, family="mono", colour="ink"), glue=True)
                )
                if first.get(name):
                    words = text_piece("first in", BODY, family=self.label_family)
                    pieces.append(replace(words, glue=True))
                    pieces += [replace(p, glue=True) for p in first[name]]
            groups.append(pieces)
        if carried:
            groups.append([
                text_piece(self._carried_words(), BODY, family=self.label_family, italic=True),
                replace(math_piece(r"\ldots", FORMULA), glue=True),
                replace(
                    text_piece(", ".join(carried), BODY, family="mono", colour="ink"), glue=True
                ),
            ])  # fmt: skip
        flat: list[Piece] = []
        for pieces in groups:
            if flat:
                flat.append(replace(text_piece("", BODY), width=12.0))
            flat += pieces
        y = self._flow(g, flat, x0, right, y, 22.0, tags)
        c = self.theme.colors
        symbols = self._symbols()
        if symbols:
            y += 22.0
            g.text(MARGIN, y, "symbols", size=BODY, fill=c.muted, family=self.label_family,
                   italic=True)  # fmt: skip
            pieces = []
            for i, s in enumerate(symbols):
                if i:
                    pieces.append(text_piece("·", BODY, family=self.label_family))
                pieces.append(math_piece(s.symbol, FORMULA, issues=self.issues,
                                         where="document symbols: "))  # fmt: skip
                pieces += inline(s.label, BODY, FORMULA, family=self.label_family)
            y = self._flow(g, pieces, x0, right, y, 20.0)
        ops = self._glossed()
        if ops:
            y += 22.0
            g.text(MARGIN, y, "operators", size=BODY, fill=c.muted, family=self.label_family,
                   italic=True)  # fmt: skip
            flat = []
            for i, (tex, gloss) in enumerate(ops):
                if i:
                    flat.append(text_piece("·", BODY, family=self.label_family))
                flat.append(math_piece(tex, FORMULA))
                flat += inline(gloss, BODY, FORMULA, family=self.label_family)
            y = self._flow(g, flat, x0, right, y, 20.0)
        return y + 8.0

    def _is_partial(self) -> bool:
        """A figure of some stages with its diagram: it lists only what it draws (section 12)."""
        return self.chosen is not None and self.part == "all"

    def _drawn_math(self) -> list[str]:
        """The source of every formula drawn so far: diagram, stubs and definitions."""
        out: list[str] = []
        for item, _, _ in self.scene.walk():
            if isinstance(item, Group) and item.role == "math" and item.title:
                out.append(_shape(item.title))
        return out

    def _symbols(self) -> list[Any]:
        """The document symbols the figure lists. A partial figure lists those it draws."""
        symbols = list(self.model.spec.symbols)
        if not self._is_partial():
            return symbols
        drawn = self._drawn_math()
        return [s for s in symbols if any(_shape(s.symbol) in text for text in drawn)]

    def _glossed(self) -> list[tuple[str, str]]:
        """Operators outside the standard set that the figure draws, with their gloss.

        A partial figure also glosses the operator of a node it does not draw
        when a stub or a ``needs`` line prints it (section 12).
        """
        out: list[tuple[str, str]] = []
        seen: set[str] = set()
        drawn = self._drawn_math() if self._is_partial() else []
        for node in self._figure_ops():
            label = self.grammar.operator(node)
            if not label or self._words(label):
                continue
            parts = operator_parts(label)
            if node.id not in self.drawn:
                parts = [p for p in parts if any(_shape(p) in text for text in drawn)]
            for part in parts:
                if part in seen or not glossed(part, self.grammar.variables):
                    continue
                seen.add(part)
                spec = node.spec
                gloss = (spec.op if isinstance(spec, OpNode) and spec.op else None) or (
                    node.spec.concept or node.label
                )
                out.append((part, gloss))
        return out

    def _words(self, tex: str) -> bool:
        return bool(prose_words(tex))

    def _size_sources(self) -> tuple[dict[str, list[ConfigRef]], bool]:
        out: dict[str, list[ConfigRef]] = {}
        for node in self.model.nodes:
            for rec in node.config:
                if rec.dim is not None and not any(r.key == rec.key for r in out.get(rec.dim, [])):
                    out.setdefault(rec.dim, []).append(rec)
        return out, bool(out)

    def _where_table(self, g: Group, y: float) -> float:
        c = self.theme.colors
        tags = self._track_tags()
        names = self._where_dims()
        lettered = [n for n in names if n in self.grammar.letters]
        carried = [n for n in names if n not in self.grammar.letters]
        sources, _ = self._size_sources()
        first = self._first_in()
        right = self.width - MARGIN
        names_w = max((text_width(n, BODY, "mono") for n in lettered), default=0.0)
        label_x = max(MARGIN + 132.0, MARGIN + 32.0 + names_w + 12.0)
        cols = (MARGIN + 14.0, MARGIN + 32.0, label_x, MARGIN + 336.0, MARGIN + 420.0, right)
        y += 26.0
        heads = ("index", "dimension", "label", "role", "enters", "size")
        for x, head, anchor in zip(cols, heads, ("middle", "start", "start", "start", "start",
                                                  "end"), strict=True):  # fmt: skip
            g.text(x, y, head, size=CAPTION, fill=c.muted, family=self.label_family,
                   anchor=anchor)  # fmt: skip
        documented = False
        track_names = {self.model.row(r).name for t in self.tracks for r in t.rows}
        y += 22.0
        for name in lettered:
            letter = self.grammar.letters[name]
            dim = self.model.dim(name)
            if name in track_names:
                g.rect(MARGIN - 8.0, y - 13.0, self.theme.strokes.track_bar, 17.0, fill=c.track)
            piece = math_piece(letter.tex, FORMULA, letters=True)
            draw_line(g, Line((piece,), 0.0, 0.0, "index"), cols[0] - piece.width / 2, y,
                      self.theme, tags)  # fmt: skip
            g.text(cols[1], y, name, size=BODY, fill=c.ink, family="mono")
            # a label wraps, never cut: it can name the method a config chose (section 5)
            labels = wrap(dim.label or "", cols[3] - cols[2] - 8.0, BODY, self.label_family)
            for k, part in enumerate(labels):
                g.text(cols[2], y + 15.0 * k, part, size=BODY, fill=c.muted,
                       family=self.label_family)  # fmt: skip
            g.text(cols[3], y, dim.role, size=BODY, fill=c.muted, family=self.label_family,
                   italic=True)  # fmt: skip
            if first.get(name):
                op = self._introducer(name)
                num = self._number_of(op, letter.tag) if op else ""
                pieces = [*first[name][:1]]
                if num:
                    pieces.append(text_piece(f"({num})", BODY, family=self.label_family))
                draw_line(g, Line(tuple(pieces), 0.0, 0.0, "enters"), cols[4], y, self.theme)
            else:
                g.text(cols[4], y, "input", size=BODY, fill=c.muted, family=self.label_family)
            size = dim.size_text
            if dim.size is not None and self.plan and name not in sources:
                size += " *"
                documented = True
            g.text(cols[5], y, size, size=BODY, fill=c.ink, family="mono", anchor="end")
            y += 20.0 + 15.0 * max(len(labels) - 1, 0)
        if carried:
            dims = [self.model.dim(n) for n in carried]
            piece = math_piece(r"\ldots", FORMULA)
            draw_line(g, Line((piece,), 0.0, 0.0, "index"), cols[0] - piece.width / 2, y,
                      self.theme)  # fmt: skip
            names_text = ", ".join(carried)
            names = wrap(names_text, cols[3] - cols[1] - 8.0, BODY, "mono")
            for k, line in enumerate(names):
                g.text(cols[1], y + 18.0 * k, line, size=BODY, fill=c.ink, family="mono")
            at = cols[1] + text_width(names[-1], BODY, "mono") + 8.0
            below = at > cols[3] - 120.0 or len(names) > 1
            ly = y + 18.0 * (len(names) if below else 0)
            at = cols[2] if below else max(cols[2], at)
            said = wrap(self._carried_words(" by every step"), cols[3] - at - 8.0, BODY,
                        self.label_family)  # fmt: skip
            for k, part in enumerate(said):  # wraps, never cut (section 5)
                g.text(at, ly + 15.0 * k, part, size=BODY, fill=c.muted, family=self.label_family)
            ly += 15.0 * max(len(said) - 1, 0)
            roles = wrap(", ".join(dict.fromkeys(d.role for d in dims)), cols[4] - cols[3] - 8.0,
                         BODY, self.label_family)  # fmt: skip
            for k, part in enumerate(roles):
                g.text(cols[3], y + 15.0 * k, part, size=BODY, fill=c.muted,
                       family=self.label_family, italic=True)  # fmt: skip
            ly = max(ly, y + 15.0 * (len(roles) - 1))
            g.text(cols[4], y, "input", size=BODY, fill=c.muted, family=self.label_family)
            sizes = wrap(", ".join(d.size_text for d in dims), cols[5] - cols[4] - 50.0, BODY,
                         "mono")  # fmt: skip
            for k, line in enumerate(sizes):
                g.text(cols[5], y + 18.0 * k, line, size=BODY, fill=c.ink, family="mono",
                       anchor="end")  # fmt: skip
            y = max(ly, y + 18.0 * (len(sizes) - 1)) + 20.0
        notes = self._size_notes(sources, carried, [*lettered, *carried])
        if documented:
            notes.append("* stated in the spec, not read from the data or the config.")
        y += 6.0
        for note in notes:
            for line in wrap(note, right - cols[1], CAPTION, self.label_family):
                g.text(cols[1], y, line, size=CAPTION, fill=c.muted, family=self.label_family)
                y += 15.0
        symbols = self._symbols()
        if symbols:
            y += 11.0
            g.text(cols[0] - 6.0, y, "symbol", size=CAPTION, fill=c.muted,
                   family=self.label_family)  # fmt: skip
            g.text(cols[2], y, "label", size=CAPTION, fill=c.muted, family=self.label_family)
            if any(s.value for s in symbols):
                g.text(cols[5], y, "value", size=CAPTION, fill=c.muted, family=self.label_family,
                       anchor="end")  # fmt: skip
            y += 22.0
            for s in symbols:
                piece = math_piece(s.symbol, FORMULA, issues=self.issues,
                                   where="document symbols: ")  # fmt: skip
                draw_line(g, Line((piece,), 0.0, 0.0, "symbol"), cols[0] - piece.width / 2, y,
                          self.theme)  # fmt: skip
                self._flow(g, inline(s.label, BODY, FORMULA, family=self.label_family), cols[2],
                           cols[5] - 80.0, y, 18.0)  # fmt: skip
                if s.value:
                    g.text(cols[5], y, s.value, size=BODY, fill=c.ink, family="mono",
                           anchor="end")  # fmt: skip
                y += 20.0
        return y - 4.0

    def _introducer(self, name: str) -> NodeView | None:
        """The operation that adds an index: by ``introduce``, or as a new contraction target."""
        for node in self.model.nodes:
            if node.is_op and name in self.grammar.added(node):
                return node
        return None

    def _number_of(self, op: NodeView, tag: str) -> str:
        base = self.numbers.get(op.id, "")
        for d in self.definitions:
            if op.id in d.nodes and d.kind == "lines":
                for row in d.rows:
                    if tag and row.lhs and tag in script_tags(row.lhs):
                        return (row.number or "").strip("()")
        return base

    def _size_notes(
        self, sources: Mapping[str, list[ConfigRef]], carried: list[str], order: list[str]
    ) -> list[str]:
        if not sources:
            return []
        groups: dict[str, list[str]] = {}
        for name in sorted(sources, key=lambda n: order.index(n) if n in order else len(order)):
            recs = sources[name]
            text = " + ".join(
                lead.strip() + " " + " · ".join(entries) if lead.strip() else " · ".join(entries)
                for lead, entries in provenance_entries(recs, values=False, files=len(self.files))
            )
            if name in carried:
                who = "carried"
            else:
                letter = self.grammar.letter(name)
                who = f"|{letter.tag or letter.tex}|" if letter else name
            groups.setdefault(text.replace(" · ", " + "), []).append(who)
        parts = [f"{', '.join(dict.fromkeys(who))} {text}" for text, who in groups.items()]
        return ["Sizes: " + ". ".join(parts) + "."]

    # ------------------------------------------------------------ footer

    def _footer(self, y: float) -> float:
        c = self.theme.colors
        self._rule(y - 4.0)
        g = self.scene.group(role="footer")
        y += 14.0
        right = self.width - MARGIN
        lines: list[str] = []
        diagram = self.part in ("all", "diagram")
        ones = [u.group for u in self.units.values() if u.group and u.group.kind == "one_of"]
        eaches = [u.group for u in self.units.values() if u.group and u.group.kind == "each_of"]
        if diagram and ones:
            marked = [grp for grp in ones if self._configured(grp)]
            first = "Brace: exactly one branch runs."
            unmarked = " ".join(self._no_default(grp) for grp in ones if grp not in marked)
            if marked:
                x = MARGIN
                g.text(x, y, first, size=CAPTION, fill=c.muted, family=self.label_family)
                x += text_width(first, CAPTION, self.label_family) + 8.0
                g.circle(x, y - 3.3, 2.0, fill=c.ink)
                rest = "marks the configured member." if self.plan else "marks the default."
                rest = f"{rest} {unmarked}".strip()
                for i, line in enumerate(wrap(rest, right - x - 6.0, CAPTION, self.label_family)):
                    g.text(x + 6.0 if i == 0 else MARGIN, y, line, size=CAPTION, fill=c.muted,
                           family=self.label_family)  # fmt: skip
                    y += 15.0
            else:
                lines.append(f"{first} {unmarked}".strip())
        if diagram and eaches:
            lines.append("Bracket: every branch runs.")
        if diagram and self.stubbed:
            lines.append("to and from name an edge that is not drawn.")
        if self.full and self.definitions and self.part in ("all", "diagram"):
            where = " in part definitions." if self.part == "diagram" else " below."
            lines.append("(n): definition n" + where)
        for i, track in enumerate(self.tracks, 1):
            look = (
                "heavy lines, underlined letters" if i == 1 else "double lines, double underlines"
            )
            name = self._track_title(i, track).split(": ", 1)[1]
            lines.append(f"Track {i}: {look}, tag {i} at each start and branch. Grey objects do "
                         f"not carry {name}.")  # fmt: skip
        calls = [r for n in self.model.nodes if n.id in self.drawn for r in n.config if r.argument]
        if calls and self.full:  # the sentence of the schema style: the config, not the call file
            lines.append(call_sentence(self.model))
        lines.extend(c for c in self.model.spec.caveats if self._concerns_drawn(c))
        lines.append("Sizes are labels.")
        lines.extend(guard_lines(self.model))
        lines.append(self._notice())
        for line in lines:
            for part in wrap(line, right - MARGIN, CAPTION, self.label_family):
                g.text(MARGIN, y, part, size=CAPTION, fill=c.muted, family=self.label_family)
                y += 15.0
        return y - 15.0

    def _no_default(self, group: GroupView) -> str:
        """The footer sentence for a group with no mark (section 8).

        A concept figure has no config, so it says the spec names no default.
        A plan says the config does not choose.
        """
        name = group.label or group.id
        return (
            f"The config does not choose {name}."
            if self.plan
            else (f"No default is stated for {name}.")
        )

    def _concerns_drawn(self, caveat: str) -> bool:
        """Whether a caveat of the spec concerns a mark of the figure (section 12).

        A figure of some stages leaves out a caveat that names only groups it
        does not draw, by their label or id.
        """
        if self.chosen is None:
            return True
        named = [
            g for g in self.model.groups if g.kind in ("one_of", "each_of")
            and any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", caveat, re.IGNORECASE)
                    for n in {g.label or g.id, g.id})
        ]  # fmt: skip
        return not named or any(m in self.drawn for g in named for m in g.members)

    def _notice(self) -> str:
        spec = self.model.spec
        if self.plan_text:  # a plan says what it is read from, and that nothing was run
            text = f"Schematic. Positions and lengths carry no size. {self.plan_text}"
            if len(self.files) == 1:  # section 6: one file is named once
                text += f" Keys are of {self.files[0].rsplit('/', 1)[-1]}."
            return text
        text = f"Schematic. Positions and lengths carry no size. Source: spec {spec.id}"
        prov = spec.provenance
        if prov is not None and prov.repository and prov.commit:
            text += f", following {prov.repository} at {prov.commit[:7]}"
        text += "."
        if self.plan:
            files = ", ".join(dict.fromkeys(f.rsplit("/", 1)[-1] for f in self.files))
            text += f" Plan of {files}."
            if len(self.files) == 1:
                text += f" Keys are of {files}."
        return text

    # ------------------------------------------------------------ page

    def _page_rule(self) -> None:
        """Section 12: one warning when the figure is taller than a page, with one suggestion."""
        w, h = self.scene.width, self.scene.height
        limit = PAGE * w / DESIGN_WIDTH
        if h <= limit:
            return
        if self.part == "all" and self.full:
            advice = "Render part=diagram, part=definitions and part=where."
        else:
            runs, alone = self._stage_runs(limit)
            here = ",".join(g.tag or g.id for g in self.stage_groups if g.id in (self.chosen or []))
            runs = [s for s in runs if s != here]  # never suggest the figure itself
            advice = " ".join([*(f"Render stages={s}." for s in runs), *alone])
        self.issues.append(
            f"figure is {h:.0f} px tall at {w:.0f} px, a page holds {limit:.0f} px. {advice}"
        )

    def _stage_runs(self, limit: float) -> tuple[list[str], list[str]]:
        """Groups of consecutive stages that fit a page, and the stages too tall alone.

        Stages are added in order while the group fits. A stage's height runs
        from its heading to the next heading, so its stubs and signatures count.
        """
        tops = getattr(self, "band_tops", [])
        if not tops:
            return ["<tags>"], []
        ends = [y for _, y in tops[1:]] + [self.diagram_bottom]
        heights = [(tag, end - y) for (tag, y), end in zip(tops, ends, strict=True)]
        overhead = self.scene.height - (self.diagram_bottom - tops[0][1])
        runs: list[str] = []
        current: list[str] = []
        total = overhead
        for tag, h in heights:
            if current and total + h > limit:
                runs.append(",".join(current))
                current, total = [], overhead
            current.append(tag)
            total += h
        if current:
            runs.append(",".join(current))
        # a stage figure lists fewer symbols than the whole one, so the height is a guess
        alone = [
            f"Stage {tag} alone is about {overhead + h:,.0f} px." for tag, h in heights
            if overhead + h > limit
        ]  # fmt: skip
        return runs, alone


# ---------------------------------------------------------------------- helpers


def _n(v: float) -> str:
    text = f"{round(v, 2):.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _shape(source: str) -> str:
    """A formula as the glyphs it draws and their script structure, to compare two formulas.

    ``t_0`` and ``t_{0}`` give the same text. Spaces and commas are dropped.
    A formula that does not parse is its own source.
    """
    try:
        root = parse(source)
    except MathError:
        return source

    def visit(node: MathNode) -> str:
        if node.kind == "glyph":
            return "" if chr(node.cp) == "," else chr(node.cp)
        if node.kind == "space":
            return ""
        text = "".join(visit(c) for c in node.children)
        if node.base is not None:
            text += visit(node.base)
        if node.kind == "accent":
            return f"{node.accent}({text})"
        if node.sub is not None:
            text += "_(" + visit(node.sub) + ")"
        if node.sup is not None:
            text += "^(" + visit(node.sup) + ")"
        return text

    return visit(root)


def _breaks(source: str) -> list[int]:
    """Indices where a formula may break: before a top-level relation, else a binary operator."""
    relations: list[int] = []
    binaries: list[int] = []
    depth = 0
    i = 0
    while i < len(source):
        ch = source[i]
        if ch == "\\":
            m = re.match(r"\\([A-Za-z]+|.)", source[i:])
            word = m.group(1) if m else ""
            if depth == 0 and i > 0 and word in ("le", "ge", "ne", "approx", "equiv", "sim"):
                relations.append(i)
            if depth == 0 and i > 0 and word in ("cdot", "times", "cap", "cup", "circ"):
                binaries.append(i)
            if word in ("{", "}"):
                depth += 1 if word == "{" else -1
            i += 1 + len(word)
            continue
        if ch in "{([":
            depth += 1
        elif ch in "})]":
            depth -= 1
        elif depth == 0 and i > 0 and ch in "=<>":
            relations.append(i)
        elif depth == 0 and i > 0 and ch in "+-/−":
            j = i
            while j > 0 and source[j - 1] == " ":
                j -= 1
            if source[max(j - 2, 0) : j] == "\\,":
                j -= 2
            binaries.append(j)
        i += 1
    return relations or binaries


def _own_group_layers(units: list[Unit], layer: dict[int, int]) -> None:
    """A node that is not a member never shares the layer of a group (section 11).

    It moves one layer down, and every later layer of the band with it, so each
    edge still points down and a side input still sits just above its consumer.
    """
    for _ in range(len(units)):
        rows: dict[int, list[Unit]] = {}
        for u in units:
            rows.setdefault(layer[id(u)], []).append(u)
        for at in sorted(rows):
            others = [u for u in rows[at] if u.group is None]
            if not others or len(others) == len(rows[at]):
                continue
            for u in units:
                if layer[id(u)] > at:
                    layer[id(u)] += 1
            for u in others:
                layer[id(u)] = at + 1
            break
        else:
            return


def _parts(
    units: list[Unit], preds: Mapping[int, list[Unit]], succs: Mapping[int, list[Unit]]
) -> list[list[Unit]]:
    """The units of a band in parts that its edges join, each part in band order."""
    order = {id(u): i for i, u in enumerate(units)}
    seen: set[int] = set()
    out: list[list[Unit]] = []
    for u in units:
        if id(u) in seen:
            continue
        part, todo = [], [u]
        seen.add(id(u))
        while todo:
            v = todo.pop()
            part.append(v)
            for w in [*preds[id(v)], *succs[id(v)]]:
                if id(w) not in seen:
                    seen.add(id(w))
                    todo.append(w)
        out.append(sorted(part, key=lambda v: order[id(v)]))
    return out


def _topological(units: list[Unit], preds: Mapping[int, list[Unit]]) -> list[Unit]:
    order: list[Unit] = []
    done: set[int] = set()
    pending = list(units)
    while pending:
        progress = False
        for u in list(pending):
            if all(id(p) in done for p in preds[id(u)]):
                order.append(u)
                done.add(id(u))
                pending.remove(u)
                progress = True
        if not progress:  # a cycle through groups: keep spec order
            order += pending
            break
    return order


def _isotonic(desired: list[float], weight: list[float], gap: list[float]) -> list[float]:
    """Positions closest to ``desired`` (weighted least squares) that keep order and gaps."""
    n = len(desired)
    offset = [0.0] * n
    for i in range(1, n):
        offset[i] = offset[i - 1] + gap[i - 1]
    blocks: list[list[float]] = []
    for i in range(n):
        blocks.append([weight[i] * (desired[i] - offset[i]), weight[i], 1.0])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            top = blocks.pop()
            blocks[-1][0] += top[0]
            blocks[-1][1] += top[1]
            blocks[-1][2] += top[2]
    out: list[float] = []
    for total, w, count in blocks:
        out.extend([total / w] * int(count))
    return [q + o for q, o in zip(out, offset, strict=True)]


def _slots(
    ports: Mapping[str, list[tuple[float, str]]], spans: Mapping[str, float] | None = None
) -> dict[tuple[str, str], float]:
    """Offsets of edges that share a port, 12 px apart, ordered by the far end.

    Many edges at one port share the port's span: the step shrinks below 12 px.
    """
    out: dict[tuple[str, str], float] = {}
    for node, items in ports.items():
        items = sorted(items)
        n = len(items)
        span = (spans or {}).get(node.split("|")[0])
        step = PORT_STEP if span is None else min(PORT_STEP, span / max(n, 1))
        for i, (_, key) in enumerate(items):
            out[(node, key)] = (i - (n - 1) / 2) * step
    return out


Segment = tuple[Point, Point, Point, Point]


def _orthogonal(points: Sequence[Point], side: bool, with_owner: bool = False) -> Any:
    """A route as horizontal and vertical runs on one grid.

    A piece that moves in both x and y becomes a vertical run, a horizontal run and
    a vertical run. A side entry runs down, then arrives level. A drop that is
    less than one lane off its column is snapped to the column of its end.
    """
    pts = list(points)
    close = len(pts) == 2 and not side and 0.5 < abs(pts[0][0] - pts[1][0]) <= WIRE_LANE
    if close and pts[1][1] > pts[0][1]:
        pts[0] = (pts[1][0], pts[0][1])
    out: list[Point] = [pts[0]]
    owner: list[int] = [0]
    for i, (a, b) in enumerate(itertools.pairwise(pts)):
        last = i == len(pts) - 2
        dy = b[1] - a[1]
        if abs(a[0] - b[0]) >= 0.5 and abs(dy) >= 0.5:
            if (last and side) or (not last and abs(pts[i + 2][0] - b[0]) < 0.5):
                out.append((a[0], b[1]))
            elif dy > 0:
                out.append((a[0], b[1] - min(20.0, dy / 2)))
                out.append((b[0], b[1] - min(20.0, dy / 2)))
            else:
                out.append((a[0], (a[1] + b[1]) / 2))
                out.append((b[0], (a[1] + b[1]) / 2))
        out.append(b)
        owner += [i] * (len(out) - len(owner))
    return (out, owner) if with_owner else clean_route(out)


def _segments(points: Sequence[Point], side: bool) -> list[Segment]:
    """Straight pieces of a route, each as a degenerate cubic for the samplers."""
    return [(a, a, b, b) for a, b in itertools.pairwise(_orthogonal(points, side))]


def _approached(points: list[Point], entry: float) -> list[Point]:
    """A route into a side port that arrives level from outside it (section 11).

    The last piece arrives in the direction from its start to the port. When
    that start is not at least 10 px outside the port, a point 16 px outside
    and up to 24 px above the port is added, so the arrowhead points at the node.
    """
    *head, end = points
    prev = head[-1]
    if (prev[0] - end[0]) * entry >= 10.0:
        return points
    y = min(end[1] - 12.0, max(prev[1] + 6.0, end[1] - 24.0))
    return [*head, (end[0] + 16.0 * entry, y), end]


def _samples(seg: Segment) -> list[Point]:
    """Points along a piece, about 4 px apart, ends included."""
    a, _, _, b = seg
    n = max(8, int((abs(b[0] - a[0]) + abs(b[1] - a[1])) / 4.0))
    return [_bezier(seg, k / n) for k in range(n + 1)]


Rect = tuple[float, float, float, float]


def _hits(
    points: Sequence[Point], boxes: Sequence[Rect], side: bool, rails: Sequence[Rect] = ()
) -> int:
    """How many boxes a route runs through, and how many rails it runs along for 12 px.

    Boxes and rails are ``(x0, y0, x1, y1)``. A route stays inside the box of its points.
    """
    rx0 = min(q[0] for q in points) - 2.0
    rx1 = max(q[0] for q in points) + 2.0
    ry0 = min(q[1] for q in points) - 2.0
    ry1 = max(q[1] for q in points) + 2.0
    rects = [r for r in boxes if r[0] < rx1 and rx0 < r[2] and r[1] < ry1 and ry0 < r[3]]
    lines = [r for r in rails if r[0] < rx1 and rx0 < r[2] and r[1] < ry1 and ry0 < r[3]]
    hit: set[int] = set()
    run: dict[int, int] = {}
    for seg in _segments(points, side):
        xs = [q[0] for q in seg]
        ys = [q[1] for q in seg]
        x0, x1, y0, y1 = min(xs) - 1.0, max(xs) + 1.0, min(ys) - 1.0, max(ys) + 1.0
        near = [
            i for i, (a, b, c, d) in enumerate(rects)
            if i not in hit and a < x1 and x0 < c and b < y1 and y0 < d
        ]  # fmt: skip
        close = [
            i for i, (a, b, c, d) in enumerate(lines) if a < x1 and x0 < c and b < y1 and y0 < d
        ]
        run = {i: n for i, n in run.items() if i in close}
        if not near and not close:
            continue
        for x, y in _samples(seg)[1:-1]:
            for i in near:
                a, b, c, d = rects[i]
                if a < x < c and b < y < d:
                    hit.add(i)
            for i in close:
                a, b, c, d = lines[i]
                if a < x < c and b < y < d:
                    run[i] = run.get(i, 0) + 1
                    if run[i] >= 4:
                        hit.add(-1 - i)
                else:
                    run[i] = 0
    return len(hit)


def _jogs(points: Sequence[Point]) -> int:
    """Pieces of a route that run more across than down: a flat jog."""
    return sum(
        1 for a, b in itertools.pairwise(points)
        if abs(b[0] - a[0]) > 20.0 and abs(b[0] - a[0]) > 2.0 * abs(b[1] - a[1])
    )  # fmt: skip


def _cost(points: Sequence[Point]) -> float:
    """How hard a route is to follow: its length, its bends, and each flat jog across."""
    length = sum(abs(b[0] - a[0]) + abs(b[1] - a[1]) for a, b in itertools.pairwise(points))
    return length + 200.0 * _jogs(points) + 40.0 * (len(points) - 2)


def _cross(a: Sequence[Point], b: Sequence[Point]) -> bool:
    """Whether two polylines cross. Touching ends, such as a shared port, do not count."""
    for (p, q), (r, s) in itertools.product(itertools.pairwise(a), itertools.pairwise(b)):
        if max(p[0], q[0]) < min(r[0], s[0]) or max(r[0], s[0]) < min(p[0], q[0]):
            continue
        if max(p[1], q[1]) < min(r[1], s[1]) or max(r[1], s[1]) < min(p[1], q[1]):
            continue
        d1 = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        d2 = (q[0] - p[0]) * (s[1] - p[1]) - (q[1] - p[1]) * (s[0] - p[0])
        d3 = (s[0] - r[0]) * (p[1] - r[1]) - (s[1] - r[1]) * (p[0] - r[0])
        d4 = (s[0] - r[0]) * (q[1] - r[1]) - (s[1] - r[1]) * (q[0] - r[0])
        if d1 * d2 < 0 and d3 * d4 < 0:
            return True
    return False


def _touches(box: Box, points: Sequence[Point]) -> bool:
    """Whether a point lies within 2 px of a box."""
    x0, y0, x1, y1 = box.x - 2.0, box.y - 2.0, box.x + box.w + 2.0, box.y + box.h + 2.0
    return any(x0 < x < x1 and y0 < y < y1 for x, y in points)


def _within(x: float, width: float, span: tuple[float, float] | None) -> bool:
    """Whether a text from ``x``, ``width`` wide, lies inside a column span. No span holds all."""
    return span is None or (span[0] - 0.5 <= x and x + width <= span[1] + 0.5)


def _rect(box: Box) -> tuple[float, float, float, float]:
    return box.x, box.y, box.x + box.w, box.y + box.h


def _pitches(lines: Sequence[Line]) -> list[float]:
    """Baseline steps between stacked lines: 15 px, more when tall notation needs it."""
    return [max(STUB_LINE, a.descent + b.ascent + 2.0) for a, b in itertools.pairwise(lines)]


def _merged_rows(
    rows: Sequence[tuple[float, float, list[tuple[float, float]]]],
) -> list[tuple[float, float, list[tuple[float, float]]]]:
    """Layers whose spans overlap or nearly touch, as one row with the gaps they share."""
    out: list[tuple[float, float, list[tuple[float, float]]]] = []
    for top, bot, gaps in sorted(rows, key=lambda r: r[0]):
        if out and top < out[-1][1] + 24.0:
            t0, b0, g0 = out[-1]
            out[-1] = (t0, max(b0, bot), _intersect(g0, gaps))
        else:
            out.append((top, bot, list(gaps)))
    return out


def _intersect(
    a: Sequence[tuple[float, float]], b: Sequence[tuple[float, float]]
) -> list[tuple[float, float]]:
    """The x ranges free in both lists, at least 8 px wide."""
    out: list[tuple[float, float]] = []
    for lo, hi in a:
        for lo2, hi2 in b:
            x0, x1 = max(lo, lo2), min(hi, hi2)
            if x1 - x0 >= 8.0:
                out.append((x0, x1))
    return out


def _nearest_gap(gaps: Sequence[tuple[float, float]], want: float) -> float | None:
    """The x in a free range nearest to ``want``, 4 px inside the range."""
    best: float | None = None
    for lo, hi in gaps:
        x = min(max(want, lo + 4.0), hi - 4.0)
        if best is None or abs(x - want) < abs(best - want):
            best = x
    return best


def _bezier(p: Sequence[Point], t: float) -> Point:
    a, b, c, d = p
    u = 1 - t
    return (
        u**3 * a[0] + 3 * u * u * t * b[0] + 3 * u * t * t * c[0] + t**3 * d[0],
        u**3 * a[1] + 3 * u * u * t * b[1] + 3 * u * t * t * c[1] + t**3 * d[1],
    )


def _first_hit(points: list[Point], boxes: list[Box], side: bool) -> tuple[int, Box] | None:
    """The first piece of a route that runs through a box, with that box.

    The index counts the pieces of ``points``, not the runs they expand to.
    """
    route, owner = _orthogonal(points, side, with_owner=True)
    for k, (a, b) in enumerate(itertools.pairwise(route)):
        reach = Box(min(a[0], b[0]), min(a[1], b[1]), abs(b[0] - a[0]), abs(b[1] - a[1])).grown(1.0)
        near = [bx for bx in boxes if bx.overlaps(reach)]
        if not near:
            continue
        for x, y in _samples((a, a, b, b))[1:-1]:
            for box in near:
                if box.x < x < box.x2 and box.y < y < box.y2:
                    return owner[k + 1], box
    return None


def _shift_path(d: str, dx: float) -> str:
    numbers = re.split(r"([MLCQ])", d)
    out: list[str] = []
    for token in numbers:
        if token in ("M", "L", "C", "Q") or not token.strip():
            out.append(token)
            continue
        values = [float(v) for v in token.replace(",", " ").split()]
        moved = [v + dx if i % 2 == 0 else v for i, v in enumerate(values)]
        out.append(" ".join(_n(v) for v in moved))
    return "".join(out)


def _brace(
    g: Group,
    ax: float,
    ay: float,
    bx: float,
    by: float,
    depth: float,
    direction: float,
    colour: str,
    width: float,
    tip_x: float | None,
    *,
    vertical: bool = False,
    bracket: bool = False,
) -> Point:
    """A curly brace (or a square bracket) from A to B. Returns the tip.

    Horizontal braces point down for ``direction`` 1 and up for -1. Vertical
    braces point left for -1. The tip sits at ``tip_x`` when given, else in the middle.
    """
    if vertical:
        nx, ny = direction, 0.0
    else:
        nx, ny = 0.0, direction
    tx, ty = bx - ax, by - ay
    ln = math.hypot(tx, ty) or 1.0
    tx, ty = tx / ln, ty / ln
    if bracket:
        d = (
            f"M{_n(ax + nx * depth)} {_n(ay + ny * depth)}L{_n(ax)} {_n(ay)}"
            f"L{_n(bx)} {_n(by)}L{_n(bx + nx * depth)} {_n(by + ny * depth)}"
        )
        g.path(d, stroke=colour, sw=width, cap=None)
        mx = tip_x if tip_x is not None else (ax + bx) / 2
        return (mx, ay + ny * depth if not vertical else (ay + by) / 2)
    h = depth / 2
    if vertical or tip_x is None:
        mx, my = (ax + bx) / 2, (ay + by) / 2
    else:
        mx, my = tip_x, ay
    r = min(h, abs(mx - ax) / 2 if not vertical else ln / 4, abs(bx - mx) / 2 if not vertical
            else ln / 4)  # fmt: skip
    r = max(r, 0.5)

    def p(x: float, y: float) -> str:
        return f"{_n(x)} {_n(y)}"

    sa = (ax + nx * h, ay + ny * h)
    sb = (bx + nx * h, by + ny * h)
    sm = (mx + nx * h, my + ny * h)
    tip = (mx + nx * depth, my + ny * depth)
    d = (
        f"M{p(ax, ay)}C{p(*sa)} {p(*sa)} {p(sa[0] + tx * r, sa[1] + ty * r)}"
        f"L{p(sm[0] - tx * r, sm[1] - ty * r)}C{p(*sm)} {p(*sm)} {p(*tip)}"
        f"C{p(*sm)} {p(*sm)} {p(sm[0] + tx * r, sm[1] + ty * r)}"
        f"L{p(sb[0] - tx * r, sb[1] - ty * r)}C{p(*sb)} {p(*sb)} {p(bx, by)}"
    )
    g.path(d, stroke=colour, sw=width, cap=None)
    return tip
