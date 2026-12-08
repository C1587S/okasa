"""Notation in the flow layouts: operation symbols, formulas and ``$…$`` in notes.

Every flow layout of v0.2 and the view art print notation through this module,
so a symbol, a formula line and the notation in a note look the same in every
figure. The glyphs come from the outline table of :mod:`okasa.math` in every
theme. One formula is one group with
``color`` set to the caller's colour and ``aria-label`` set to its source. Its
paths paint ``currentColor``.

Text is notation when it parses and holds no words. A word is a run of two or
more plain letters outside a command, as in the math style. Anything else falls
back to text, drawn as v0.2 drew it: a symbol in the serif of the old symbol
mark, a formula in the caller's family, a note with its ``$`` signs as written.
:func:`notation_issues` names each fallback as a warning, and :func:`report`
puts the warnings on the scene. A figure never fails on a formula.

The rule for symbols that are wider than the operation mark is the docstring of
:func:`symbol_mark`.
"""

from __future__ import annotations

import re
import warnings
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import pairwise

from okasa.math import Formula, formula
from okasa.math.grammar import is_notation, prose_words
from okasa.scene.primitives import Canvas, Group, Scene
from okasa.scene.text import text_width, wrap
from okasa.semantics.model import BARE_OPS, SemanticModel, VariantSetModel
from okasa.spec.models import FormulaCases, OpNode, version_key

__all__ = [
    "FLOOR",
    "FORMULA",
    "SYMBOL",
    "Line",
    "NotationFallbackWarning",
    "Piece",
    "SymbolMark",
    "condition_pieces",
    "draw_formula",
    "draw_lines",
    "draw_symbol",
    "flow",
    "formula_rows",
    "is_math",
    "label_beside",
    "lines_height",
    "math_piece",
    "notation_issues",
    "note_lines",
    "note_paragraph",
    "report",
    "setting",
    "stack",
    "symbol_mark",
    "symbol_piece",
    "text_piece",
    "words_and_math",
]

#: Type step ``symbol``: an operator symbol in its circle or pill, px.
SYMBOL = 16.0
#: Type step ``formula``: formulas and inline notation, px.
FORMULA = 14.0
#: The type floor. Nothing is set smaller.
FLOOR = 11.0
#: Radius of the 28 px operation circle that the ``symbol`` step is made for.
MARK_R = 14.0
#: Clear space between a symbol and the outline of its pill, px, on each side.
SYMBOL_PAD = 6.0
#: The symbol of an operation without one (:attr:`NodeView.symbol`). It is the italic f.
PLACEHOLDER = "ƒ"
#: Space between two notation pieces of one line, px.
MATH_GAP = 4.0
#: Least room a label needs beside a pill, else it goes below the mark, px.
LABEL_ROOM = 96.0

# The text form of the v0.2 symbol mark, kept for symbols that are not notation.
_UPRIGHT = set("ΣμΔ⋈∩⊕δ×÷+−·|")
_SANS_SYMBOLS = set("⊕⋈∩")
_ELLIPSIS = "…"


class NotationFallbackWarning(UserWarning):
    """Text in a notation field that is drawn as text: it does not parse or holds words."""


# ------------------------------------------------------------------ setting


def _measure_key() -> tuple[float, ...]:
    """How text is measured now (:func:`okasa.scene.text.measured_as`). Part of each cache key."""
    return tuple(text_width("m", 10.0, family) for family in ("sans", "serif", "math", "mono"))


def setting(source: str, size: float) -> Formula:
    """Typeset ``source`` at ``size`` px, or return the fallback with its warning.

    Words make a fallback too: the
    result then has no ``box`` and its ``warning`` names the words. Results are
    cached, so measuring and drawing set each formula once.
    """
    return _setting(source, size, _measure_key())


@lru_cache(maxsize=8192)
def _setting(source: str, size: float, key: tuple[float, ...]) -> Formula:
    """:func:`setting`, cached. ``key`` is :func:`_measure_key`: a fallback width needs it."""
    words = prose_words(source)
    if words:
        width = text_width(source, size, "mono")
        warning = (
            f"notation {source!r} holds words ({', '.join(words[:3])}). "
            "Prose belongs in notes or caveats"
        )
        return Formula(source, size, width, 0.78 * size, 0.22 * size, None, warning)
    return formula(source, size=size)


def is_math(source: str) -> bool:
    """True when ``source`` is drawn as notation: it parses and holds no words."""
    return bool(source.strip()) and setting(source, FORMULA).box is not None


def draw_formula(canvas: Canvas, made: Formula, x: float, y: float, *, fill: str) -> Group:
    """Draw a typeset formula at the baseline point ``(x, y)`` as one group.

    The group has ``color`` set to ``fill`` and the source as its ``title`` and
    ``aria-label``. The glyphs paint ``currentColor``.
    """
    holder = canvas.group(role="math", title=made.source, color=fill, aria_label=made.source)
    for item in made.items(x, y, fill="currentColor"):
        if isinstance(item, Group):
            holder.children.extend(item.children)
        else:
            holder.children.append(item)
    return holder


# ------------------------------------------------------------------ pieces and lines


@dataclass(frozen=True)
class Piece:
    """One run of a line: words, or notation set from the outline table.

    Attributes
    ----------
    text
        The words, or the notation source.
    width
        Advance in px.
    size
        Size in px.
    formula
        The typeset notation. ``None`` for words and for a fallback.
    family, weight, italic
        Type of words.
    fill
        Colour. ``None`` takes the colour of the line.
    glue
        No space and no line break before this piece, as for a comma after notation.
    """

    text: str
    width: float
    size: float
    formula: Formula | None = None
    family: str = "sans"
    weight: int = 400
    italic: bool = False
    fill: str | None = None
    glue: bool = False

    @property
    def is_math(self) -> bool:
        """True when the piece is drawn from the outline table."""
        return self.formula is not None

    def _style(self) -> tuple[object, ...]:
        return (self.size, self.family, self.weight, self.italic, self.fill)


def text_piece(
    text: str,
    size: float,
    *,
    family: str = "sans",
    weight: int = 400,
    italic: bool = False,
    fill: str | None = None,
    glue: bool = False,
) -> Piece:
    """A run of words as a piece."""
    width = text_width(text, size, family, weight)
    return Piece(text, width, size, None, family, weight, italic, fill, glue)


def math_piece(
    source: str,
    size: float = FORMULA,
    *,
    family: str = "serif",
    weight: int = 400,
    italic: bool = False,
    fill: str | None = None,
    glue: bool = False,
) -> Piece:
    """Notation as a piece. A fallback is ``source`` as words in ``family``.

    ``family``, ``weight`` and ``italic`` are the type of the fallback. Pass the
    type v0.2 used for the same text, so a figure of an old spec keeps its look.
    """
    made = setting(source, size)
    if made.box is None:
        return text_piece(
            source, size, family=family, weight=weight, italic=italic, fill=fill, glue=glue
        )
    return Piece(source, made.width, size, made, family, weight, italic, fill, glue)


def _gap(a: Piece, b: Piece) -> float:
    if b.glue:
        return 0.0
    if a.is_math and b.is_math:
        return MATH_GAP
    words = b if not b.is_math else a
    return text_width(" ", words.size, words.family, words.weight)


@dataclass(frozen=True)
class Line:
    """One line of pieces. :meth:`draw` writes it at a baseline."""

    pieces: tuple[Piece, ...]

    @property
    def width(self) -> float:
        """Advance of the line in px."""
        total = 0.0
        for i, piece in enumerate(self.pieces):
            total += piece.width + (_gap(self.pieces[i - 1], piece) if i else 0.0)
        return total

    @property
    def has_math(self) -> bool:
        """True when a piece of the line is drawn from the outline table."""
        return any(p.is_math for p in self.pieces)

    @property
    def ascent(self) -> float:
        """Height above the baseline in px. Words count 0.72 em."""
        return max(
            (p.formula.ascent if p.formula else 0.72 * p.size for p in self.pieces), default=0.0
        )

    @property
    def descent(self) -> float:
        """Depth below the baseline in px. Words count 0.24 em."""
        return max(
            (p.formula.descent if p.formula else 0.24 * p.size for p in self.pieces), default=0.0
        )

    @property
    def text(self) -> str:
        """The line as plain text, with notation as its source."""
        out = ""
        for i, piece in enumerate(self.pieces):
            out += ("" if not i or piece.glue else " ") + piece.text
        return out

    def draw(self, canvas: Canvas, x: float, y: float, *, fill: str, anchor: str = "start") -> None:
        """Draw at the baseline ``y``. ``x`` is the start, middle or end of the line.

        Runs of words with one style become one text item. A line of words alone
        is one text with the anchor of the caller, as a plain text line would be.
        """
        runs = self._runs()
        if len(runs) == 1 and not runs[0].is_math:
            self._words(canvas, runs[0], x, y, fill, anchor)
            return
        width = Line(tuple(runs)).width
        left = x - (width if anchor == "end" else width / 2 if anchor == "middle" else 0.0)
        for i, run in enumerate(runs):
            if i:
                left += _gap(runs[i - 1], run)
            if run.formula is not None:
                draw_formula(canvas, run.formula, left, y, fill=run.fill or fill)
            elif run.text.strip():  # a run of spaces only moves the pen
                self._words(canvas, run, left, y, fill, "start")
            left += run.width

    def _runs(self) -> list[Piece]:
        """Join neighbouring words of one style into one piece."""
        runs: list[Piece] = []
        for piece in self.pieces:
            last = runs[-1] if runs else None
            if (
                last is not None
                and not last.is_math
                and not piece.is_math
                and last._style() == piece._style()
            ):
                text = last.text + ("" if piece.glue else " ") + piece.text
                runs[-1] = replace(
                    last, text=text, width=text_width(text, last.size, last.family, last.weight)
                )
                continue
            runs.append(piece)
        return runs

    @staticmethod
    def _words(canvas: Canvas, run: Piece, x: float, y: float, fill: str, anchor: str) -> None:
        canvas.text(
            x,
            y,
            run.text,
            size=run.size,
            fill=run.fill or fill,
            family=run.family,
            weight=run.weight,
            italic=run.italic,
            anchor=anchor,
        )


# ------------------------------------------------------------------ words and notation


def words_and_math(
    text: str,
    size: float,
    *,
    math_size: float = FORMULA,
    family: str = "sans",
    weight: int = 400,
    italic: bool = False,
    fill: str | None = None,
) -> list[Piece]:
    """Split a line of prose with ``$…$`` into pieces of words and notation.

    The text between two ``$`` is notation at ``math_size``. The rest is words.
    A ``$`` without its partner stays a character of the words. Notation that
    falls back keeps its ``$`` signs, as v0.2 printed it. A piece written
    against its neighbour, as ``$x$,``, is glued to it.
    """
    parts = text.split("$")
    if len(parts) % 2 == 0:  # an odd number of $: the last one has no partner
        parts = [*parts[:-2], parts[-2] + "$" + parts[-1]]
    out: list[Piece] = []
    pending_glue = False
    for i, part in enumerate(parts):
        if i % 2:
            glue = bool(out) and not parts[i - 1][-1:].isspace()
            made = setting(part, math_size)
            if made.box is None or not part.strip():
                piece = text_piece(
                    f"${part}$",
                    size,
                    family=family,
                    weight=weight,
                    italic=italic,
                    fill=fill,
                    glue=glue,
                )
            else:
                piece = Piece(part, made.width, math_size, made, family, weight, italic, fill, glue)
            out.append(piece)
            pending_glue = True
            continue
        words = part.split()
        for k, word in enumerate(words):
            glue = k == 0 and pending_glue and not part[:1].isspace()
            out.append(
                text_piece(
                    word, size, family=family, weight=weight, italic=italic, fill=fill, glue=glue
                )
            )
        pending_glue = False
    return out


def condition_pieces(
    text: str,
    size: float,
    *,
    math_size: float = FORMULA,
    family: str = "sans",
    italic: bool = False,
    fill: str | None = None,
) -> list[Piece]:
    """A ``needs`` item or a ``when`` value: notation as a whole when it holds a relation.

    The relations are ``=``, ``<``, ``>``, ``\\le``, ``\\ge``, ``\\in`` and
    ``\\ne``. Text with a relation
    that does not parse falls back to words. Text without one is words.
    """
    if is_notation(text) and is_math(text):
        return [math_piece(text, math_size, family=family, fill=fill)]
    return [text_piece(w, size, family=family, italic=italic, fill=fill) for w in text.split()]


# ------------------------------------------------------------------ breaking lines

_COMMAND = re.compile(r"\\([A-Za-z]+|.)")
_QUADS = ("quad", "qquad")
_REL_COMMANDS = ("le", "leq", "ge", "geq", "ne", "neq", "approx", "equiv", "sim", "in", "to")
_BIN_COMMANDS = ("cdot", "times", "cap", "cup", "circ")
_SIGNS = set("+-−/=<>:")
_LAST_COMMAND = re.compile(r"\\([A-Za-z]+)$")


def _breaks(source: str) -> list[tuple[int, int]]:
    """Where a formula may break, as ``(end of head, start of rest)``.

    First at a top-level ``\\quad``, which the rest drops. Else before a
    top-level relation. Else before a top-level binary operator. Else between
    two top-level atoms. Last, inside brackets but never inside braces, at the
    shallowest bracket level that has one: after a comma, before a binary
    operator or between two atoms.
    """
    quads: list[tuple[int, int]] = []
    relations: list[tuple[int, int]] = []
    binaries: list[tuple[int, int]] = []
    atoms: list[tuple[int, int]] = []  # between two top-level atoms
    inner: dict[int, list[tuple[int, int]]] = {}  # inside brackets, by level: the last resort
    braces = brackets = 0
    i = 0
    while i < len(source):
        ch = source[i]
        depth = braces + brackets
        head = source[:i].rstrip()
        before = head[-1:]
        command = _LAST_COMMAND.search(head)
        after_sign = before in _SIGNS or bool(
            command and command.group(1) in (*_REL_COMMANDS, *_BIN_COMMANDS, *_QUADS)
        )  # a line never ends with an operator or a relation
        atom_start = (
            before not in ("", "_", "^", "\\", "(", "[")
            and not after_sign
            and not (before.isalnum() and ch.isalnum())  # never inside a number or a word
        )
        new_atom = depth == 0 and atom_start
        starts = ch.isalnum() or ch in "([" or (ch == "\\" and source[i + 1 : i + 2].isalpha())
        if braces == 0 and brackets > 0 and atom_start and starts:
            inner.setdefault(brackets, []).append((i, i))
        if ch == "\\":
            m = _COMMAND.match(source, i)
            word = m.group(1) if m else ""
            end = i + 1 + len(word)
            if depth == 0 and i > 0:
                if word in _QUADS:
                    quads.append((i, end))
                elif word in _REL_COMMANDS:
                    relations.append((i, i))
                elif word in _BIN_COMMANDS:
                    binaries.append((i, i))
                elif new_atom and word.isalpha():
                    atoms.append((i, i))
            if word in ("{", "}"):
                braces += 1 if word == "{" else -1
            i = end
            continue
        if new_atom and (ch.isalnum() or ch in "(["):
            atoms.append((i, i))
        if ch == "{":
            braces += 1
        elif ch == "}":
            braces -= 1
        elif ch in "([":
            brackets += 1
        elif ch in ")]":
            brackets -= 1
        elif depth == 0 and i > 0 and ch in "=<>":
            relations.append((i, i))
        elif braces == 0 and i > 0 and ch in "+-/−":
            j = i
            while j > 0 and source[j - 1] == " ":
                j -= 1
            if source[max(j - 2, 0) : j] == "\\,":
                j -= 2
            if brackets == 0:
                binaries.append((j, j))
            else:
                inner.setdefault(brackets, []).append((j, j))
        elif braces == 0 and brackets > 0 and ch == ",":
            inner.setdefault(brackets, []).append((i + 1, i + 1))
        i += 1
    shallow = sorted(set(inner[min(inner)])) if inner else []
    return quads or relations or binaries or atoms or shallow


def _fit_math(piece: Piece, room: float) -> list[Piece]:
    """Break notation that is wider than ``room`` into pieces of one line each.

    The break is the last one of :func:`_breaks` that keeps the head inside the
    room. The continuation starts with its sign. A part without a break stays
    whole and wider than the room. It is never set smaller.
    """
    if piece.width <= room or piece.formula is None:
        return [piece]
    source = piece.text
    cuts = [
        (a, b)
        for a, b in _breaks(source)
        if source[:a].strip()
        and source[b:].strip()
        and is_math(source[:a].strip())
        and is_math(source[b:].strip())
    ]
    if not cuts:
        return [piece]
    best = cuts[0]
    for a, b in cuts:
        if setting(source[:a].strip(), piece.size).width <= room:
            best = (a, b)
    head = math_piece(source[: best[0]].strip(), piece.size, fill=piece.fill, glue=piece.glue)
    rest = math_piece(source[best[1] :].strip(), piece.size, fill=piece.fill)
    return [*_fit_math(head, room), *_fit_math(rest, room)]


def flow(pieces: Sequence[Piece], max_width: float, *, max_lines: int | None = None) -> list[Line]:
    """Fill pieces into lines no wider than ``max_width``, breaking between words.

    Notation never breaks inside a piece unless the piece alone is wider than
    the line. Then it breaks at a ``\\quad``, a relation or a binary operator.
    A part without a break stays whole, so a line can be wider than
    ``max_width``. The caller measures :attr:`Line.width` and widens its node.
    A word that is wider than the line is split as :func:`okasa.scene.text.wrap`
    splits it. With ``max_lines`` the last kept line ends with an ellipsis.
    """
    room = max(max_width, 1.0)
    tokens: list[Piece] = []
    for i, piece in enumerate(pieces):
        if piece.is_math:
            tail = 0.0  # words glued after the notation, as a comma, stay on its last line
            for after in pieces[i + 1 :]:
                if not after.glue or after.is_math:
                    break
                tail += after.width
            tokens.extend(_fit_math(piece, room - tail))
        elif text_width(piece.text, piece.size, piece.family, piece.weight) > room:
            parts = wrap(piece.text, room, piece.size, piece.family, piece.weight) or [piece.text]
            tokens.extend(
                replace(
                    text_piece(
                        p,
                        piece.size,
                        family=piece.family,
                        weight=piece.weight,
                        italic=piece.italic,
                        fill=piece.fill,
                    ),
                    glue=piece.glue and k == 0,
                )
                for k, p in enumerate(parts)
            )
        else:
            tokens.append(piece)
    units: list[list[Piece]] = []
    for token in tokens:
        if token.glue and units:
            units[-1].append(token)
        else:
            units.append([token])
    lines: list[list[Piece]] = []
    for unit in units:
        if lines and Line(tuple(lines[-1] + unit)).width <= room:
            lines[-1].extend(unit)
        else:
            lines.append(list(unit))
    out = [Line(tuple(line)) for line in lines]
    if max_lines is not None and len(out) > max_lines:
        out = out[:max_lines]
        out[-1] = _with_ellipsis(out[-1], room)
    return out


def _with_ellipsis(line: Line, room: float) -> Line:
    """End a line with an ellipsis, dropping pieces from its end until it fits."""
    pieces = list(line.pieces)
    while pieces:
        last = next((p for p in reversed(pieces) if not p.is_math), pieces[-1])
        mark = text_piece(_ELLIPSIS, last.size, family=last.family, fill=last.fill)
        candidate = Line((*pieces, mark))
        if candidate.width <= room or len(pieces) == 1:
            return candidate
        pieces.pop()
    return line


def note_lines(
    text: str,
    max_width: float,
    *,
    size: float,
    math_size: float = FORMULA,
    family: str = "sans",
    weight: int = 400,
    italic: bool = False,
    max_lines: int | None = None,
) -> list[Line]:
    """Wrap a note that may hold ``$…$`` notation.

    A note without notation wraps exactly as :func:`okasa.scene.text.wrap`, so
    its lines are the text lines of v0.2. That holds too for a note whose ``$``
    signs hold no valid notation, such as ``$HOME`` or ``$SCRATCH`` in a shell path.
    """
    key = _measure_key()
    return list(
        _note_lines(text, max_width, size, math_size, family, weight, italic, max_lines, key)
    )


@lru_cache(maxsize=4096)
def _note_lines(
    text: str,
    max_width: float,
    size: float,
    math_size: float,
    family: str,
    weight: int,
    italic: bool,
    max_lines: int | None,
    key: tuple[float, ...],
) -> tuple[Line, ...]:
    """:func:`note_lines`, cached: layouts measure a node many times while they search a plan."""
    pieces = (
        words_and_math(text, size, math_size=math_size, family=family, weight=weight,
                       italic=italic)
        if "$" in text
        else []
    )  # fmt: skip
    if not any(p.is_math for p in pieces):
        rows = wrap(text, max_width, size, family, weight, max_lines)
        return tuple(
            Line((text_piece(r, size, family=family, weight=weight, italic=italic),)) for r in rows
        )
    return tuple(flow(pieces, max_width, max_lines=max_lines))


#: Least clear space between the descent of one line and the ascent of the next, px.
LINE_CLEAR = 2.0


def _advance(line: Line, after: Line, pitch: float) -> float:
    """Distance between two baselines: the pitch, or more for tall notation."""
    return max(pitch, line.descent + after.ascent + LINE_CLEAR)


def _tail(line: Line, pitch: float) -> float:
    """Distance from the last baseline to the next free one: the pitch, more for deep notation.

    A line of words has a descent of about 0.3 of its pitch. Notation that goes
    deeper, as a script under a sum, adds the difference.
    """
    if not line.has_math:
        return pitch
    return pitch + max(0.0, line.descent - 0.3 * pitch)


def lines_height(lines: Sequence[Line], pitch: float) -> float:
    """Distance from the first baseline to the next free baseline after the last line.

    For lines of words it is ``len(lines) * pitch``. A line with notation that
    is taller or deeper than the pitch adds what it needs.
    """
    if not lines:
        return 0.0
    gaps = sum(_advance(a, b, pitch) for a, b in pairwise(lines))
    return gaps + _tail(lines[-1], pitch)


def stack(
    blocks: Sequence[Sequence[Line]],
    pitch: float,
    *,
    gap: float = 0.0,
    top: float | None = None,
) -> tuple[list[tuple[Line, float]], float]:
    """Place the lines of several paragraphs, one under the other.

    Parameters
    ----------
    blocks
        Paragraphs of lines. Empty ones are skipped.
    pitch
        Distance between two baselines of words.
    gap
        Extra space between two paragraphs.
    top
        The ascent the caller left above the first baseline. A first line with
        taller notation moves down by the difference. ``None`` moves nothing.

    Returns
    -------
    tuple
        Each line with the offset of its baseline from the first baseline the
        caller planned, and the height: the offset of the next free baseline.
        For lines of words that is ``n * pitch + gap * (paragraphs - 1)``.
    """
    lines = [(line, k) for k, block in enumerate(b for b in blocks if b) for line in block]
    if not lines:
        return [], 0.0
    off = max(0.0, lines[0][0].ascent - top) if top is not None else 0.0
    out: list[tuple[Line, float]] = []
    for i, (line, block) in enumerate(lines):
        if i:
            before, previous = lines[i - 1]
            off += _advance(before, line, pitch) + (gap if block != previous else 0.0)
        out.append((line, off))
    return out, off + _tail(lines[-1][0], pitch)


def draw_lines(
    canvas: Canvas,
    lines: Sequence[Line],
    x: float,
    y: float,
    *,
    pitch: float,
    fill: str,
    anchor: str = "start",
) -> float:
    """Draw lines from the first baseline ``y``. Return the next free baseline."""
    for i, line in enumerate(lines):
        line.draw(canvas, x, y, fill=fill, anchor=anchor)
        y += _advance(line, lines[i + 1], pitch) if i + 1 < len(lines) else _tail(line, pitch)
    return y


def note_paragraph(
    canvas: Canvas,
    x: float,
    y: float,
    text: str,
    max_width: float,
    *,
    size: float,
    fill: str,
    family: str = "sans",
    weight: int = 400,
    italic: bool = False,
    anchor: str = "start",
    line_height: float = 1.35,
    max_lines: int | None = None,
    math_size: float = FORMULA,
) -> float:
    """:func:`okasa.scene.parts.paragraph` for text that may hold ``$…$`` notation.

    Text without notation gives the same items as ``paragraph``. Return the
    next free baseline.
    """
    lines = note_lines(
        text,
        max_width,
        size=size,
        math_size=math_size,
        family=family,
        weight=weight,
        italic=italic,
        max_lines=max_lines,
    )
    return draw_lines(canvas, lines, x, y, pitch=size * line_height, fill=fill, anchor=anchor)


def _rows_of(spec: OpNode) -> list[tuple[str, str | None]]:
    """The rows of a formula: ``(notation, condition)``. A string or a list has no condition."""
    if spec.formula is None:
        return []
    if isinstance(spec.formula, FormulaCases):
        # design: open. The v0.2 layouts print a case as ``lhs = value, when``, one row
        # per case, as formula_lines did. The brace of the math style is not drawn here.
        return [(f"{spec.formula.lhs} = {c.value}", c.when) for c in spec.formula.cases]
    if isinstance(spec.formula, str):
        return [(spec.formula, None)]
    return [(line, None) for line in spec.formula]


def formula_rows(
    spec: object,
    max_width: float,
    *,
    size: float = FORMULA,
    family: str = "serif",
    italic: bool = False,
    words_size: float | None = None,
    max_lines: int | None = None,
) -> list[Line]:
    """The formula of an operation as lines no wider than ``max_width``.

    A string is one row, a list one row per item, cases one row per case:
    ``lhs = value,`` then the condition, notation or words by the relation rule
    of :func:`condition_pieces`. A row that is wider than the line breaks at a
    relation or a binary operator. A row that is not notation falls back to
    words in ``family`` and ``italic``, wrapped as v0.2 wrapped it.

    Parameters
    ----------
    spec
        The spec of a node. Nodes that are not operations have no rows.
    size
        Size of the notation, by default the ``formula`` step.
    words_size
        Size of the words of a fallback or a condition. Defaults to ``size``.
    max_lines
        Keep at most this many lines. The last one ends with an ellipsis.
    """
    if not isinstance(spec, OpNode):
        return []
    words = size if words_size is None else words_size
    rows = tuple(_rows_of(spec))
    return list(
        _formula_rows(rows, max_width, size, family, italic, words, max_lines, _measure_key())
    )


@lru_cache(maxsize=4096)
def _formula_rows(
    rows: tuple[tuple[str, str | None], ...],
    max_width: float,
    size: float,
    family: str,
    italic: bool,
    words: float,
    max_lines: int | None,
    key: tuple[float, ...],
) -> tuple[Line, ...]:
    """:func:`formula_rows` for the rows of a formula, cached."""
    out: list[Line] = []
    for source, when in rows:
        piece = math_piece(source, size, family=family, italic=italic)
        if not piece.is_math:
            lines = wrap(f"{source}, {when}" if when else source, max_width, words, family)
            out += [Line((text_piece(r, words, family=family, italic=italic),)) for r in lines]
            continue
        pieces = [piece]
        if when:
            pieces.append(text_piece(",", words, family=family, glue=True))
            pieces += condition_pieces(when, words, math_size=size, family=family, italic=italic)
        out += flow(pieces, max_width)
    if max_lines is not None and len(out) > max_lines:
        out = out[:max_lines]
        out[-1] = _with_ellipsis(out[-1], max_width)
    return tuple(out)


# ------------------------------------------------------------------ symbols


@dataclass(frozen=True)
class SymbolMark:
    """A measured operation mark: a circle or a pill, and the symbol in it.

    Attributes
    ----------
    source
        The symbol as written in the spec.
    formula
        The typeset symbol. ``None`` when it is drawn as text.
    size
        Size of the symbol in px.
    half
        Half the width of the mark. It equals ``r`` for a circle.
    r
        Half the height of the mark.
    """

    source: str
    formula: Formula | None
    size: float
    half: float
    r: float

    @property
    def width(self) -> float:
        """Width of the mark in px."""
        return 2 * self.half

    @property
    def pill(self) -> bool:
        """True when the symbol is wider than the circle."""
        return self.half > self.r + 1e-9

    @property
    def italic(self) -> bool:
        """For the text form: italic unless every character is an upright sign."""
        return not all(ch in _UPRIGHT for ch in self.source)

    @property
    def family(self) -> str:
        """For the text form: ``sans`` for the signs that are small in serif fonts."""
        return "sans" if self.source and all(ch in _SANS_SYMBOLS for ch in self.source) else "serif"


def _text_mark(symbol: str, r: float) -> SymbolMark:
    """The v0.2 mark: the symbol as serif text, 16 px for one character, else 14 px."""
    size = 16.0 if len(symbol) <= 1 else 14.0
    if symbol and all(ch in _SANS_SYMBOLS for ch in symbol):
        size += 3.0
    half = max(r, text_width(symbol, size, "serif") / 2 + SYMBOL_PAD)
    return SymbolMark(symbol, None, size, half, r)


def symbol_mark(symbol: str, *, r: float = MARK_R) -> SymbolMark:
    """Measure the mark of an operation symbol. One rule for every v0.2 layout.

    1. The symbol is set at the ``symbol`` step, 16 px, from the outline table.
       A mark smaller than the 28 px circle scales the size with its radius,
       never below the 11 px floor.
    2. The circle keeps a symbol up to its own width, with 6 px clear on each side.
    3. A longer symbol is drawn in a pill that grows with it. The pill keeps the
       height of the circle.
    4. The layout makes the node at least as wide as the mark. Where a layout
       puts the label beside the mark and the pill leaves less than
       :data:`LABEL_ROOM` beside it, the label goes below the mark.
    5. Nothing is cut and nothing is set smaller. No text leaves its node.

    A symbol that is not notation keeps the text mark of v0.2.

    Parameters
    ----------
    symbol
        The symbol as written, or :data:`PLACEHOLDER` for an operation without one.
    r
        Radius of the circle. The pill has the same height.
    """
    size = max(FLOOR, round(SYMBOL * r / MARK_R, 2))
    if symbol == PLACEHOLDER and BARE_OPS.get():
        return SymbolMark("", None, size, r, r)
    source = "f" if symbol == PLACEHOLDER else symbol
    made = setting(source, size)
    if made.box is None:
        return _text_mark(symbol, r)
    return SymbolMark(source, made, size, max(r, made.width / 2 + SYMBOL_PAD), r)


def draw_symbol(
    canvas: Canvas,
    mark: SymbolMark,
    x: float,
    cy: float,
    *,
    fill: str,
    anchor: str = "middle",
) -> None:
    """Draw the symbol of a mark, centred on ``cy``, without the circle or pill.

    ``x`` is the middle of the symbol, or its start or end with ``anchor``.
    Notation sits on a baseline 0.3 em below ``cy``, moved only as far as needed
    to keep it 1.5 px inside the mark. A text symbol is drawn as v0.2 drew it.
    """
    made = mark.formula
    if made is None:
        if not mark.source:
            return
        canvas.text(
            x,
            cy + mark.size * 0.33,
            mark.source,
            size=mark.size,
            fill=fill,
            family=mark.family,
            italic=mark.italic,
            anchor=anchor,
        )
        return
    inside = mark.r - 1.5
    base = cy + 0.3 * mark.size
    base = min(base, cy + inside - made.descent)
    base = max(base, cy - inside + made.ascent)
    left = x - (made.width if anchor == "end" else made.width / 2 if anchor == "middle" else 0.0)
    draw_formula(canvas, made, left, base, fill=fill)


def symbol_piece(symbol: str, size: float = FORMULA, *, fill: str | None = None) -> Piece | None:
    """An operation symbol inline in a line of words, at the ``formula`` step.

    ``None`` when the symbol is not notation, so the caller keeps its v0.2 text form.
    """
    source = "f" if symbol == PLACEHOLDER else symbol
    made = setting(source, size)
    if made.box is None:
        return None
    return Piece(source, made.width, size, made, fill=fill)


def label_beside(mark: SymbolMark, room: float) -> bool:
    """True when a label fits beside the mark in ``room`` px, rule 4 of :func:`symbol_mark`."""
    return not mark.pill or room - mark.width >= LABEL_ROOM


# ------------------------------------------------------------------ warnings


def _fallback(source: str, size: float) -> str:
    return setting(source, size).warning


def notation_issues(model: SemanticModel | VariantSetModel) -> list[str]:
    """Warnings for every notation field that a v0.2 layout draws as text.

    The fields are the ``symbol`` and ``formula`` of operations and ``$…$``
    in notes. Each message names the node and the field. Order: flow order,
    then field order. A variant set reports the nodes of every variant once.
    ``$`` in a note means notation from spec 0.3 on, so the notes of older
    specs, which may name ``$HOME``, give no warning.
    """
    out: list[str] = []
    notes_hold_notation = version_key(model.spec.schema_version) >= (0, 3)

    def add(node: str, field: str, warning: str) -> None:
        if warning:
            out.append(f"node {node!r}, field {field!r}: {warning}")

    if isinstance(model, VariantSetModel):
        nodes = [n for v in model.variants for n in v.model.nodes]
    else:
        nodes = list(model.nodes)
    for node in nodes:
        spec = node.spec
        if isinstance(spec, OpNode):
            if spec.symbol:
                add(node.id, "symbol", _fallback(spec.symbol, SYMBOL))
            for source, when in _rows_of(spec):
                add(node.id, "formula", _fallback(source, FORMULA))
                if when and is_notation(when):
                    add(node.id, "formula", _fallback(when, FORMULA))
        for note in spec.notes if notes_hold_notation else ():
            for source in _dollar_parts(note):
                add(node.id, "notes", _fallback(source, FORMULA))
    for note in model.spec.notes if notes_hold_notation else ():
        for source in _dollar_parts(note):
            warning = _fallback(source, FORMULA)
            if warning:
                out.append(f"document notes: {warning}")
    return list(dict.fromkeys(out))


def _dollar_parts(text: str) -> list[str]:
    parts = text.split("$")
    if len(parts) % 2 == 0:
        parts = parts[:-1]
    return [p for i, p in enumerate(parts) if i % 2 and p.strip()]


def report(scene: Scene, model: SemanticModel | VariantSetModel) -> None:
    """Put the notation warnings of a model on a scene and issue them once each.

    They join ``scene.meta["issues"]`` and go out as
    :class:`NotationFallbackWarning`.
    """
    issues = notation_issues(model)
    if not issues:
        return
    known = [str(m) for m in scene.meta.get("issues", [])]
    scene.meta["issues"] = list(dict.fromkeys([*known, *issues]))
    for message in issues:
        warnings.warn(f"notation: {message}", NotationFallbackWarning, stacklevel=3)
