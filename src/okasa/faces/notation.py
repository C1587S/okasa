"""The ``notation`` face: a node as typeset notation, with no frame (math style).

A data node is its object line, for example ``x ∈ ℝ^{r×t×…}``, then its label.
An operation is its operator, for example ``Σ_r``, then the kind word of a
``one_of`` member, its ``needs`` lines, a warn line and its caveats. Full detail
adds the equation number and the provenance lines.

Every formula is one group with ``color`` set from a token and ``aria-label``
set to its source. Glyphs paint ``currentColor``, so a dark theme and the
viewer recolour them. The layout ``notation`` places this face. It passes the
grammar of the whole flow and per-node facts (equation number, kind word,
track). Without them the face draws what the node alone states.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Literal

from okasa.faces import Face, FaceContext, FaceGeometry, register
from okasa.math import Formula, formula, metrics, to_items
from okasa.math.draw import (
    UNDERLINE_DROP,
    UNDERLINE_GAP,
    UNDERLINE_INSET,
    UNDERLINE_PX,
    UNDERLINE_SHARE,
)
from okasa.math.errors import MathError
from okasa.math.grammar import (
    Grammar,
    Letter,
    Need,
    caveat_lines,
    is_notation,
    object_tex,
    operator_tex,
    prose_words,
    type_tex,
)
from okasa.scene.primitives import Group, Item, Port, Rect, Style
from okasa.scene.text import ellipsize, text_width, wrap
from okasa.semantics.model import BARE_OPS, NodeView
from okasa.spec.models import OpNode
from okasa.themes import Theme

__all__ = [
    "BODY",
    "CAPTION",
    "FORMULA",
    "HEADING",
    "SPACE",
    "SYMBOL",
    "TITLE",
    "Block",
    "Colour",
    "Line",
    "NodeFacts",
    "NotationFace",
    "Piece",
    "draw_line",
    "inline",
    "math_piece",
    "text_piece",
    "word_width",
]

# type steps of the math theme (section 3), px
TITLE = 18.0
SYMBOL = 16.0
FORMULA = 14.0
HEADING = 13.0
BODY = 12.0
CAPTION = 11.0

LABEL_GAP = 19.0  # math baseline to the label
LINE_GAP = 15.0  # per extra line
NUMBER_GAP = 5.0  # operator to its equation number
DISC_R = 2.0  # the default mark, 4 px across
DISC_LEFT = 7.0  # centre left of the kind word
MAX_WIDTH = 340.0  # widest text line of a node block
WARN_W = 10.0  # the warn shape
#: The word space of STIX Two Text in em, the font of the family ``math``.
SPACE = 0.235

Colour = Literal["ink", "muted", "edge"]


@dataclass(frozen=True)
class Piece:
    """One run of a line: notation or text.

    Attributes
    ----------
    kind
        ``math`` or ``text``.
    width
        Advance in px.
    source
        The notation source of ``math``, or the text of ``text``.
    formula
        The typeset formula of ``math``.
    size, family, italic, weight
        Type of ``text``.
    colour
        Token name: ``ink`` or ``muted``.
    letters
        For ``math``: underline every tracked letter, not only those in scripts.
    glue
        In flowed text, never break a line before this piece.
    space
        The space after this piece in a line, px. ``None`` takes the line's gap.
    """

    kind: Literal["math", "text"]
    width: float
    source: str
    formula: Formula | None = None
    size: float = BODY
    family: str = "math"
    italic: bool = False
    weight: int = 400
    colour: Colour = "muted"
    letters: bool = False
    glue: bool = False
    space: float | None = None

    @property
    def ascent(self) -> float:
        if self.formula is not None:
            return self.formula.ascent
        return self.size * 0.72

    @property
    def descent(self) -> float:
        if self.formula is not None:
            return self.formula.descent
        return self.size * 0.24


def math_piece(
    source: str,
    size: float,
    *,
    colour: Colour = "ink",
    letters: bool = False,
    issues: list[str] | None = None,
    where: str = "",
) -> Piece:
    """Typeset notation as a piece. Prose words or bad notation fall back to mono text.

    The fallback adds a warning to ``issues``. ``where`` names the
    node and the field.
    """
    words = prose_words(source)
    if words:
        if issues is not None:
            issues.append(
                f"{where}notation {source!r} holds words ({', '.join(words[:3])}). "
                "Prose belongs in notes or caveats"
            )
        width = text_width(source, size, "mono")
        made = Formula(source, size, width, 0.78 * size, 0.22 * size, None, "words")
        return Piece("math", width, source, made, size, colour=colour, letters=letters)
    made = formula(source, size=size)
    if made.warning and issues is not None:
        issues.append(f"{where}{made.warning}")
    return Piece("math", made.width, source, made, size, colour=colour, letters=letters)


def word_width(text: str, size: float, family: str = "math", weight: int = 400) -> float:
    """The width of a run of upright words, exact in the family ``math``.

    That family draws text in STIX Two Text, whose letters and digits have the
    advances of the math table. A space is ``SPACE`` em. Other characters,
    other families and bold text are estimated as ``text_width`` does.
    """
    if family != "math" or weight >= 600:
        return text_width(text, size, family, weight)
    total = 0.0
    for ch in text:
        if ch == " ":
            total += SPACE * size
            continue
        try:
            total += metrics.glyph(ord(ch)).advance * size
        except MathError:
            total += text_width(ch, size, family)
    return total


def text_piece(
    text: str,
    size: float,
    *,
    family: str = "math",
    italic: bool = False,
    weight: int = 400,
    colour: Colour = "muted",
    exact: bool = False,
) -> Piece:
    """A run of text as a piece. ``exact`` measures upright words with ``word_width``."""
    if exact and not italic:
        width = word_width(text, size, family, weight)
    else:
        width = text_width(text, size, family, weight)
    return Piece("text", width, text, None, size, family, italic, weight, colour)


def inline(
    text: str,
    size: float,
    math_size: float,
    *,
    family: str = "math",
    colour: Colour = "muted",
    issues: list[str] | None = None,
    where: str = "",
) -> list[Piece]:
    """Split prose with ``$…$`` notation into pieces (section 7, notes)."""
    out: list[Piece] = []
    parts = text.split("$")
    for i, part in enumerate(parts):
        if not part.strip():
            continue
        if i % 2:
            out.append(math_piece(part, math_size, colour=colour, issues=issues, where=where))
        else:
            out.append(text_piece(part.strip(), size, family=family, colour=colour))
    return out


@dataclass(frozen=True)
class Line:
    """A line of pieces at a baseline, relative to the block's first baseline.

    ``x`` is the left end relative to the column, ``gap`` the space between
    pieces. A piece with its own ``space`` sets the space after it.
    """

    pieces: tuple[Piece, ...]
    baseline: float
    x: float
    role: str
    gap: float = 4.0

    def after(self, piece: Piece) -> float:
        """Return the space after a piece of this line."""
        return self.gap if piece.space is None else piece.space

    @property
    def width(self) -> float:
        return sum(p.width for p in self.pieces) + sum(self.after(p) for p in self.pieces[:-1])

    @property
    def ascent(self) -> float:
        return max((p.ascent for p in self.pieces), default=0.0)

    @property
    def descent(self) -> float:
        return max((p.descent for p in self.pieces), default=0.0)


@dataclass(frozen=True)
class NodeFacts:
    """What the layout knows about a node that the node alone does not state.

    Attributes
    ----------
    number
        Equation number printed after the operator at full detail, ``1`` or ``3a``.
    kind_word
        The kind word of a ``one_of`` member: its ``short``, else its label.
    marked
        The member carries the default mark (the disc).
    extra
        Lines under the label of a data node, for example ``normalization ?``.
    provenance
        Provenance lines at full detail.
    tags
        Tag of a tracked letter to its track number, 1 or 2.
    on_track
        The node is on an active track. Its notation stays ``ink``.
    dimmed
        A track is active and the node is not on it: notation in ``muted``.
    width
        The widest text line, px.
    """

    number: str | None = None
    kind_word: str | None = None
    marked: bool = False
    extra: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()
    tags: Mapping[str, int] = field(default_factory=dict)
    on_track: bool = False
    dimmed: bool = False
    width: float = MAX_WIDTH


@dataclass(frozen=True)
class Block:
    """A measured node: its lines around a column, with the main line first.

    Every coordinate is relative to the column x and the main baseline y.

    Attributes
    ----------
    lines
        The lines in drawing order.
    left, right
        Extent of the block around the column.
    top, bottom
        Extent above and below the main baseline (``top`` is negative).
    main_left, main_right
        Extent of the main math line, for side ports.
    disc
        Centre of the default mark, or ``None``.
    warn
        Lines that start with a warn shape: their indices in ``lines``.
    """

    lines: tuple[Line, ...]
    left: float
    right: float
    top: float
    bottom: float
    main_left: float
    main_right: float
    disc: tuple[float, float] | None = None
    warn: tuple[int, ...] = ()

    @property
    def w(self) -> float:
        return self.right - self.left

    @property
    def h(self) -> float:
        return self.bottom - self.top


def _standalone_letters(node: NodeView) -> dict[str, Letter]:
    """Letters of a node read alone: the dimension symbols, else the names upright."""
    out: dict[str, Letter] = {}
    for dim in [*(node.input_dims or ()), *(node.dims or ())]:
        if dim.name in out:
            continue
        if dim.symbol:
            out[dim.name] = Letter(dim.name, dim.symbol, dim.symbol, 1, dim.role)
        else:
            out[dim.name] = Letter(dim.name, rf"\mathrm{{{dim.name}}}", "", 5, dim.role)
    return out


@register("notation")
class NotationFace(Face):
    """Typeset notation with no frame: the object or operator, its label and conditions.

    Parameters
    ----------
    grammar
        The notation of the whole flow, from :func:`okasa.math.grammar.analyse`.
        Without it the face reads each node alone.
    facts
        Node id to what the layout knows about it.
    issues
        Warnings of fallbacks are appended here.
    """

    def __init__(
        self,
        grammar: Grammar | None = None,
        facts: Mapping[str, NodeFacts] | None = None,
        issues: list[str] | None = None,
    ) -> None:
        self.grammar = grammar
        self.facts = dict(facts or {})
        self.issues: list[str] = issues if issues is not None else []
        self._blocks: dict[tuple[str, str], Block] = {}

    # ------------------------------------------------------------ measuring

    def facts_of(self, node: NodeView) -> NodeFacts:
        """Return the facts of a node, or empty facts."""
        return self.facts.get(node.id, NodeFacts())

    def block(self, node: NodeView, ctx: FaceContext) -> Block:
        """Measure a node into its lines. The result is cached per node and detail."""
        key = (node.id, ctx.detail)
        if key not in self._blocks:
            self._blocks[key] = self._measure(node, ctx)
        return self._blocks[key]

    def _main(self, node: NodeView, facts: NodeFacts, ctx: FaceContext) -> list[Line]:
        where = f"node {node.id!r}, field 'symbol': "
        colour: Colour = "muted" if facts.dimmed else "ink"
        family = ctx.theme.type.label
        if node.is_op:
            label = (
                self.grammar.operator(node)
                if self.grammar is not None
                else operator_tex(node, _standalone_letters(node))
            )
            if label is None:
                short = ellipsize(node.short, facts.width, SYMBOL, family)
                op = text_piece(short, SYMBOL, family=family, colour=colour)
            else:
                op = math_piece(label, SYMBOL, colour=colour, issues=self.issues, where=where)
            return [Line((op,), 0.0, -op.width / 2, "main")]
        if self.grammar is not None:
            symbol, types = self.grammar.object_lines(node)
        else:
            symbol = object_tex(node)
            types = [] if node.is_external else type_tex(node.dims, _standalone_letters(node), ())
        pieces: list[Piece] = []
        if symbol is not None and types:
            pieces.append(
                math_piece(f"{symbol} {types[0]}", SYMBOL, colour=colour, issues=self.issues,
                           where=where)
            )  # fmt: skip
            if pieces[0].formula is not None and pieces[0].formula.box is None:
                pieces = [math_piece(symbol, SYMBOL, colour=colour, issues=None),
                          math_piece(types[0], SYMBOL, colour=colour)]  # fmt: skip
        elif symbol is not None:
            pieces.append(
                math_piece(symbol, SYMBOL, colour=colour, issues=self.issues, where=where)
            )
        else:
            kind = math_piece(types[0], SYMBOL, colour=colour) if types else None
            room = facts.width - (kind.width + 4.0 if kind is not None else 0.0)
            short = ellipsize(node.short, max(room, 40.0), SYMBOL, family)
            if not (BARE_OPS.get() and short != node.short):  # a document: the caption below
                pieces.append(text_piece(short, SYMBOL, family=family, colour=colour))  # says it
            if kind is not None:
                pieces.append(kind)
        main = Line(tuple(pieces), 0.0, 0.0, "main", gap=4.0)
        main = replace(main, x=-main.width / 2)
        lines = [main]
        if len(types) > 1:
            head = pieces[0].width if len(pieces) > 1 else 0.0
            lead = math_piece(r"\in \mathbb{R}", SYMBOL).width
            if symbol is not None and len(pieces) == 1:
                lead = math_piece(f"{symbol} " + r"\in \mathbb{R}", SYMBOL).width
            x = main.x + head + (main.gap if head else 0.0) + lead + SYMBOL
            for k, more in enumerate(types[1:], 1):
                cont = math_piece(more, SYMBOL, colour=colour)
                lines.append(Line((cont,), 18.0 * k, x, "main"))
        return lines

    def _needs(self, node: NodeView) -> list[Need]:
        if self.grammar is not None:
            return self.grammar.needs(node)
        spec = node.spec
        return [Need(n, is_notation(n)) for n in spec.needs] if isinstance(spec, OpNode) else []

    def _measure(self, node: NodeView, ctx: FaceContext) -> Block:
        facts = self.facts_of(node)
        theme = ctx.theme
        family = theme.type.label
        full = ctx.detail == "full"
        lines = self._main(node, facts, ctx)
        main = lines[0]
        number_line: Line | None = None
        if full and facts.number and node.is_op:
            num = text_piece(f"({facts.number})", CAPTION, family=family)
            number_line = Line((num,), 0.0, main.x + main.width + NUMBER_GAP, "number")
        stack: list[Line] = []
        ink: Colour = "muted" if facts.dimmed else "ink"
        disc: tuple[float, float] | None = None
        warn_rows: list[int] = []
        width = facts.width

        def add(pieces: Sequence[Piece], role: str, gap: float = 4.0) -> Line:
            line = Line(tuple(pieces), 0.0, 0.0, role, gap)
            line = replace(line, x=-line.width / 2)
            stack.append(line)
            return line

        if node.is_op:
            if facts.kind_word:  # the name of the member: it wraps, never cut (section 8)
                room = width - (DISC_LEFT + DISC_R if facts.marked else 0.0)
                for i, part in enumerate(wrap(facts.kind_word, room, BODY, family)):
                    kw = add([text_piece(part, BODY, family=family)], "kind")
                    if facts.marked and i == 0:
                        disc = (kw.x - DISC_LEFT, len(stack) - 1)
            for need in self._needs(node):
                if need.notation:
                    head = text_piece("needs", BODY, family=family, italic=True, colour=ink)
                    body = math_piece(need.text, BODY, colour=ink, issues=self.issues,
                                      where=f"node {node.id!r}, field 'needs': ")  # fmt: skip
                    add([head, body], "needs")
                else:  # words wrap at the block width, as caveats do
                    for part in wrap(f"needs {need.text}", width, BODY, family):
                        add([text_piece(part, BODY, family=family, italic=True, colour=ink)],
                            "needs")  # fmt: skip
            for check in node.checks:
                if check.status != "warn" or ": " not in check.label:
                    continue
                first, _, second = check.label.partition(": ")
                first = ellipsize(first, width - 40.0, BODY, family)
                second = ellipsize(second, width - 14.0, BODY, family)
                shape = replace(text_piece("", BODY, colour="ink"), width=WARN_W)
                warn = text_piece("warn", BODY, family=family, colour="ink")
                sentence = text_piece(f"  {first}:", BODY, family=family, colour="ink")
                row = add([shape, warn, sentence], "warn")
                warn_rows.append(len(stack) - 1)
                rest = text_piece(second, BODY, family=family, colour="ink")
                stack.append(Line((rest,), 0.0, row.x + WARN_W + 4.0, "warn-rest"))
        else:
            for part in wrap(node.label, width, BODY, family):
                add([text_piece(part, BODY, family=family)], "label")
            for text in facts.extra:
                for part in wrap(text, width, BODY, family):
                    add([text_piece(part, BODY, family=family)], "extra")
        for caveat in caveat_lines(node):
            for part in wrap(caveat, width, BODY, family):
                add([text_piece(part, BODY, family=family, italic=True, colour=ink)], "caveat")
        if full:
            for prov in facts.provenance:
                record = ellipsize(prov, width, CAPTION, "mono")
                add([text_piece(record, CAPTION, family="mono")], "provenance")
        # baselines: 19 px to the first line, then 15 px, more when notation is tall
        placed: list[Line] = list(lines)
        y = lines[-1].baseline
        prev_descent = max(line.descent for line in lines)
        for i, line in enumerate(stack):
            step = LABEL_GAP if i == 0 else LINE_GAP
            y += max(step, prev_descent + line.ascent + 4.0)  # room for a track underline
            placed.append(replace(line, baseline=y))
            prev_descent = line.descent
        if number_line is not None:
            placed.insert(1, number_line)
        if disc is not None:
            index = len(lines) + (1 if number_line is not None else 0) + int(disc[1])
            disc = (disc[0], placed[index].baseline - 0.3 * BODY)
        warn_idx = tuple(len(lines) + (1 if number_line else 0) + i for i in warn_rows)
        left = min(line.x for line in placed if line.pieces)
        right = max(line.x + line.width for line in placed if line.pieces)
        if disc is not None:
            left = min(left, disc[0] - DISC_R)
        top = -max(line.ascent - line.baseline for line in placed if line.pieces)
        bottom = max(line.baseline + max(line.descent, 4.0) for line in placed if line.pieces)
        return Block(
            tuple(placed),
            left,
            right,
            top,
            bottom,
            main.x,
            main.x + main.width,
            disc,
            warn_idx,
        )

    def measure(self, node: NodeView, ctx: FaceContext) -> FaceGeometry:
        """Return the size of the block and its two node ports: top centre and bottom centre."""
        b = self.block(node, ctx)
        cx, top = -b.left, 0.0
        ports = [
            Port(cx, top, node.id, None, "in", "top"),
            Port(cx, b.h, node.id, None, "out", "bottom"),
        ]
        return FaceGeometry(b.w, b.h, ports={p.id: p for p in ports})

    # ------------------------------------------------------------ drawing

    def draw(self, group: Group, node: NodeView, geometry: FaceGeometry, ctx: FaceContext) -> None:
        """Draw the block with its origin at the top-left corner."""
        b = self.block(node, ctx)
        facts = self.facts_of(node)
        ox, oy = -b.left, -b.top
        theme = ctx.theme
        tags = facts.tags if facts.on_track else {}
        for i, line in enumerate(b.lines):
            if i in b.warn:
                _warn_shape(group, ox + line.x, oy + line.baseline, theme)
            draw_line(group, line, ox, oy, theme, tags)
        if b.disc is not None:
            colour = theme.colors.muted if facts.dimmed else theme.colors.ink
            group.circle(ox + b.disc[0], oy + b.disc[1], DISC_R, fill=colour)


def _warn_shape(group: Group, x: float, y: float, theme: Theme) -> None:
    """The warn shape: a filled triangle with ``!``, 10 px wide."""
    top, base = y - 9.0, y + 0.5
    group.polygon([(x + 5.0, top), (x + 10.0, base), (x, base)], fill=theme.status.warn)
    group.rect(x + 4.5, top + 3.0, 1.0, 3.6, fill=theme.colors.card)
    group.rect(x + 4.5, base - 2.2, 1.0, 1.0, fill=theme.colors.card)


def _token(theme: Theme, colour: Colour) -> str:
    return {"ink": theme.colors.ink, "muted": theme.colors.muted, "edge": theme.colors.edge}[colour]


def draw_math(
    group: Group,
    piece: Piece,
    x: float,
    y: float,
    theme: Theme,
    tags: Mapping[str, int] | None = None,
) -> None:
    """Draw a math piece at a baseline point as one group with ``color`` and ``aria-label``.

    A tracked letter (its tag in ``tags``, in a script or anywhere with
    ``piece.letters``) sits in a nested group with ``color`` set to ``ink`` and
    gets one underline (track 1) or two (track 2), filled with ``track``.
    """
    made = piece.formula
    assert made is not None
    colour = _token(theme, piece.colour)
    holder = group.group(role="math", title=piece.source, color=colour, aria_label=piece.source)
    if made.box is None:
        holder.text(x, y, piece.source, size=made.size, fill="currentColor", family="mono")
        return
    items = to_items(made.box, x, y, fill="currentColor")
    found = items[0]
    assert isinstance(found, Group)
    children = list(found.children)
    marks: list[Item] = []
    for i, g in enumerate(made.box.glyphs):
        track = (tags or {}).get(g.tag, 0) if g.tag else 0
        if not track or not (g.script or piece.letters):
            continue
        path = children[i]
        children[i] = Group(children=[path], role="tracked", color=theme.colors.ink)
        advance = metrics.glyph(g.cp).advance * g.size
        top = y + g.y + UNDERLINE_DROP * g.size
        for j in range(2 if track == 2 else 1):
            marks.append(
                Rect(
                    x + g.x + UNDERLINE_INSET * g.size,
                    top + j * (UNDERLINE_PX + UNDERLINE_GAP),
                    advance * UNDERLINE_SHARE,
                    UNDERLINE_PX,
                    0.0,
                    Style(fill=theme.colors.track),
                )
            )
    holder.children = children + marks


def draw_line(
    group: Group,
    line: Line,
    ox: float,
    oy: float,
    theme: Theme,
    tags: Mapping[str, int] | None = None,
) -> float:
    """Draw a line of pieces with its left end at ``ox + line.x``. Return its right end."""
    x = ox + line.x
    y = oy + line.baseline
    for i, piece in enumerate(line.pieces):
        if i:
            x += line.after(line.pieces[i - 1])
        if piece.kind == "math":
            draw_math(group, piece, x, y, theme, tags)
        elif piece.source:
            group.text(
                x,
                y,
                piece.source,
                size=piece.size,
                fill=_token(theme, piece.colour),
                family=piece.family,
                italic=piece.italic,
                weight=piece.weight,
            )
        x += piece.width
    return x
