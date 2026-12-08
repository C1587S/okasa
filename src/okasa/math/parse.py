"""Parse the TeX-like notation subset of the math style into a tree.

The parser also reads the Unicode forms of v0.2 formulas, for example ``Σᵣ W[r,a]``.
It refuses everything outside the subset with a :class:`MathError` that carries the
position in the source text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import NamedTuple

from okasa.math.errors import MathError

__all__ = ["MathNode", "operator_words", "parse"]

# ---------------------------------------------------------------- tables
GREEK_LOWER = {
    "alpha": 0x1D6FC, "beta": 0x1D6FD, "gamma": 0x1D6FE, "delta": 0x1D6FF,
    "epsilon": 0x1D716, "varepsilon": 0x1D700, "zeta": 0x1D701, "eta": 0x1D702,
    "theta": 0x1D703, "vartheta": 0x1D717, "iota": 0x1D704, "kappa": 0x1D705,
    "lambda": 0x1D706, "mu": 0x1D707, "nu": 0x1D708, "xi": 0x1D709, "pi": 0x1D70B,
    "rho": 0x1D70C, "varrho": 0x1D71A, "sigma": 0x1D70E, "tau": 0x1D70F,
    "upsilon": 0x1D710, "phi": 0x1D719, "varphi": 0x1D711, "chi": 0x1D712,
    "psi": 0x1D713, "omega": 0x1D714,
}  # fmt: skip
GREEK_UPPER = {
    "Gamma": 0x393, "Delta": 0x394, "Theta": 0x398, "Lambda": 0x39B, "Xi": 0x39E,
    "Pi": 0x3A0, "Sigma": 0x3A3, "Upsilon": 0x3A5, "Phi": 0x3A6, "Psi": 0x3A8,
    "Omega": 0x3A9,
}  # fmt: skip
# command -> (code point, class)
SYMBOLS = {
    "sum": (0x2211, "op"), "prod": (0x220F, "op"), "int": (0x222B, "op"),
    "times": (0xD7, "bin"), "cdot": (0x22C5, "bin"), "cap": (0x2229, "bin"),
    "cup": (0x222A, "bin"), "otimes": (0x2297, "bin"), "oplus": (0x2295, "bin"),
    "circ": (0x2218, "bin"), "setminus": (0x2216, "bin"), "pm": (0xB1, "bin"),
    "in": (0x2208, "rel"), "notin": (0x2209, "rel"), "subset": (0x2282, "rel"),
    "subseteq": (0x2286, "rel"), "to": (0x2192, "rel"), "rightarrow": (0x2192, "rel"),
    "mapsto": (0x21A6, "rel"), "leftarrow": (0x2190, "rel"), "gets": (0x2190, "rel"),
    "leftrightarrow": (0x2194, "rel"), "Rightarrow": (0x21D2, "rel"),
    "le": (0x2264, "rel"), "leq": (0x2264, "rel"), "ge": (0x2265, "rel"),
    "geq": (0x2265, "rel"), "ne": (0x2260, "rel"), "neq": (0x2260, "rel"),
    "approx": (0x2248, "rel"), "equiv": (0x2261, "rel"), "sim": (0x223C, "rel"),
    "propto": (0x221D, "rel"), "mid": (0x2223, "rel"), "bowtie": (0x22C8, "rel"),
    "ldots": (0x2026, "ord"), "dots": (0x2026, "ord"), "cdots": (0x22EF, "ord"),
    "forall": (0x2200, "ord"), "exists": (0x2203, "ord"), "infty": (0x221E, "ord"),
    "partial": (0x2202, "ord"), "nabla": (0x2207, "ord"), "emptyset": (0x2205, "ord"),
    "prime": (0x2032, "ord"),
    "{": (0x7B, "open"), "}": (0x7D, "close"), "langle": (0x27E8, "open"),
    "rangle": (0x27E9, "close"), "lfloor": (0x230A, "open"), "rfloor": (0x230B, "close"),
    "lceil": (0x2308, "open"), "rceil": (0x2309, "close"), "lvert": (0x7C, "open"),
    "rvert": (0x7C, "close"), "|": (0x2016, "ord"),
}  # fmt: skip
NAMED_OPS = ("max", "min", "exp", "log", "arg")
# spaces in mu, 18 mu to the em
SPACES = {",": 3.0, ":": 4.0, ">": 4.0, ";": 5.0, "!": -3.0, " ": 6.0, "quad": 18.0, "qquad": 36.0}
ACCENTS = ("bar", "hat", "tilde")
WORD_COMMANDS = ("mathrm", "operatorname")
BLACKBOARD_EXCEPTIONS = {
    "C": 0x2102, "H": 0x210D, "N": 0x2115, "P": 0x2119, "Q": 0x211A, "R": 0x211D, "Z": 0x2124,
}  # fmt: skip
SCRIPT_EXCEPTIONS = {
    "B": 0x212C, "E": 0x2130, "F": 0x2131, "H": 0x210B, "I": 0x2110, "L": 0x2112,
    "M": 0x2133, "R": 0x211B,
}  # fmt: skip
UNDERSCORE = 0x5F  # not in the glyph subset: the typesetter draws it as a rule

REFUSED = {
    "text": "prose belongs in notes or caveats",
    "frac": "a stacked fraction breaks the one-line row, write a \\, / \\, b",
    "dfrac": "a stacked fraction breaks the one-line row, write a \\, / \\, b",
    "sqrt": "roots are not part of the subset",
    "left": "delimiters do not stretch, write the bracket itself",
    "right": "delimiters do not stretch, write the bracket itself",
    "begin": "environments are not part of the subset",
    "end": "environments are not part of the subset",
    "over": "a stacked fraction breaks the one-line row, write a \\, / \\, b",
    "limits": "limits are always set to the right",
    "displaystyle": "the style is not selectable",
    "color": "colour comes from the theme",
    "href": "links are not part of the subset",
    "def": "macros are not part of the subset",
    "newcommand": "macros are not part of the subset",
    "mathbf": "bold means a vector or a matrix and is reserved by the style",
    "boldsymbol": "bold means a vector or a matrix and is reserved by the style",
    "overbrace": "braces over formulas are not part of the subset",
    "underbrace": "braces under formulas are not part of the subset",
}

# v0.2 Unicode notation. Each value is a command name, or the pair ("mathbb", letter).
UNICODE_COMMANDS: dict[str, str | tuple[str, str]] = {
    "Σ": "sum", "∑": "sum", "∏": "prod", "∫": "int", "∈": "in", "ℝ": ("mathbb", "R"),
    "×": "times", "→": "to", "↦": "mapsto", "…": "ldots", "·": "cdot", "⋅": "cdot",
    "≤": "le", "≥": "ge", "≠": "ne", "≈": "approx", "∩": "cap", "∪": "cup",
    "⋈": "bowtie", "⊗": "otimes", "⊕": "oplus", "∘": "circ", "∀": "forall",
    "𝔼": ("mathbb", "E"), "μ": "mu", "δ": "delta", "η": "eta", "ρ": "rho",
    "β": "beta", "ω": "omega", "Δ": "Delta", "φ": "varphi", "λ": "lambda",
}  # fmt: skip
SUBSCRIPT_CHARS = dict(
    zip("₀₁₂₃₄₅₆₇₈₉ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ", "0123456789aehijklmnoprstuvx", strict=True)
)
SUPERSCRIPT_CHARS = dict(zip("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789", strict=True))
# class and code point of the plain characters of the syntax table
RAW = {
    "+": (0x2B, "bin"), "-": (0x2212, "bin"), "=": (0x3D, "rel"), "<": (0x3C, "rel"),
    ">": (0x3E, "rel"), "(": (0x28, "open"), ")": (0x29, "close"), "[": (0x5B, "open"),
    "]": (0x5D, "close"), ",": (0x2C, "punct"), ";": (0x3B, "punct"), ":": (0x3A, "rel"),
    ".": (0x2E, "ord"), "/": (0x2F, "ord"), "|": (0x7C, "ord"), "!": (0x21, "close"),
    "?": (0x3F, "ord"),
}  # fmt: skip

_ITEM = r"(?:[A-Za-z][′']?|…)"
BRACKET = re.compile(rf"(?<![\\A-Za-z])([A-Za-z])\[(\s*{_ITEM}(?:\s*,\s*{_ITEM})*\s*)\]")
WORD = re.compile(r"[A-Za-z0-9_,]+")


@dataclass(frozen=True)
class MathNode:
    """A node of the parsed notation.

    Attributes
    ----------
    kind
        ``row`` (children in order), ``glyph``, ``space``, ``scripts`` (a base
        with ``sub`` and ``sup``) or ``accent`` (``bar``, ``hat`` or ``tilde``
        over a base).
    cls
        TeX class: ``ord``, ``op``, ``bin``, ``rel``, ``open``, ``close`` or ``punct``.
    cp
        Code point of a glyph.
    italic
        True for variables, which are set in math italic.
    tag
        The letter or command name of a variable, so a face can find a tracked index.
    children
        Items of a ``row``.
    base, sub, sup
        Parts of ``scripts`` and ``accent`` nodes.
    mu
        Width of a ``space`` in mu, 18 mu to the em.
    pos
        Index of the first character in the source text.
    source
        The whole input text. Set on the root node only.
    """

    kind: str
    cls: str = "ord"
    cp: int = 0
    italic: bool = False
    tag: str = ""
    children: tuple[MathNode, ...] = ()
    base: MathNode | None = None
    sub: MathNode | None = None
    sup: MathNode | None = None
    mu: float = 0.0
    accent: str = ""
    pos: int = 0
    source: str = ""


# ---------------------------------------------------------------- tokens
class Token(NamedTuple):
    kind: str  # cmd, chr, {, }, _, ^
    value: str
    pos: int
    end: int


def _tokens(text: str, offset: int = 0) -> list[Token]:
    out: list[Token] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        at = offset + i
        if ch.isspace():
            i += 1
            continue
        m = BRACKET.match(text, i) if ch.isalpha() and ch.isascii() else None
        if m:
            out.append(Token("chr", ch, at, at + 1))
            out.append(Token("_", "_", at + 1, at + 1))
            out.append(Token("{", "{", at + 1, at + 1))
            out.extend(_tokens(m.group(2), offset + m.start(2)))
            out.append(Token("}", "}", m.end() + offset - 1, m.end() + offset))
            i = m.end()
            continue
        if ch in SUBSCRIPT_CHARS or ch in SUPERSCRIPT_CHARS:
            table = SUBSCRIPT_CHARS if ch in SUBSCRIPT_CHARS else SUPERSCRIPT_CHARS
            mark = "_" if table is SUBSCRIPT_CHARS else "^"
            j = i
            while j < n and text[j] in table:
                j += 1
            out.append(Token(mark, mark, at, at + 1))
            out.append(Token("{", "{", at, at))
            for k in range(i, j):
                out.append(Token("chr", table[text[k]], offset + k, offset + k + 1))
            out.append(Token("}", "}", offset + j, offset + j))
            i = j
            continue
        if ch == "\\":
            if i + 1 >= n:
                raise MathError("a backslash needs a command after it", at)
            m2 = re.compile(r"[A-Za-z]+").match(text, i + 1)
            if m2:
                out.append(Token("cmd", m2.group(), at, offset + m2.end()))
                i = m2.end()
            else:
                nxt = text[i + 1]
                out.append(Token("cmd", " " if nxt.isspace() else nxt, at, at + 2))
                i += 2
            continue
        if ch in "{}_^":
            out.append(Token(ch, ch, at, at + 1))
        elif ch in UNICODE_COMMANDS:
            target = UNICODE_COMMANDS[ch]
            if isinstance(target, tuple):
                out.append(Token("cmd", target[0], at, at + 1))
                out.append(Token("{", "{", at, at))
                out.append(Token("chr", target[1], at, at))
                out.append(Token("}", "}", at, at + 1))
            else:
                out.append(Token("cmd", target, at, at + 1))
        elif ch == "−":
            out.append(Token("chr", "-", at, at + 1))
        elif ch == "′":
            out.append(Token("chr", "'", at, at + 1))
        else:
            out.append(Token("chr", ch, at, at + 1))
        i += 1
    return out


# ---------------------------------------------------------------- parser
def _letter_cp(ch: str) -> int:
    if ch.islower():
        return 0x210E if ch == "h" else 0x1D44E + ord(ch) - 97
    return 0x1D434 + ord(ch) - 65


def _valid_commands() -> str:
    names = set(GREEK_LOWER) | set(GREEK_UPPER) | set(SYMBOLS) | set(NAMED_OPS)
    names |= {"mathbb", "mathcal", "mathrm", "operatorname", *ACCENTS}
    names |= {c for c in SPACES if c.isalpha()}
    return ", ".join("\\" + n for n in sorted(names) if n.isalpha())


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.toks = _tokens(text)
        self.i = 0

    def peek(self) -> Token | None:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def take(self) -> Token | None:
        tok = self.peek()
        self.i += 1
        return tok

    def end_pos(self) -> int:
        return len(self.text)

    def row(self, opened: Token | None) -> MathNode:
        """Parse items until the closing brace of ``opened``, or to the end."""
        items: list[list[MathNode | None]] = []  # [base, sub, sup]
        start = opened.pos if opened else 0
        while True:
            tok = self.peek()
            if tok is None:
                if opened:
                    raise MathError("unclosed {", opened.pos)
                break
            if tok.kind == "}":
                if opened is None:
                    raise MathError("unmatched }", tok.pos)
                self.take()
                break
            if tok.kind in ("_", "^"):
                self.take()
                self.script(items, tok)
                continue
            if tok.kind == "chr" and tok.value == "'":
                self.take()
                self.prime(items, tok)
                continue
            items.append([self.atom(), None, None])
        children = tuple(_freeze(it) for it in items)
        return MathNode("row", children=children, pos=start)

    def script(self, items: list[list[MathNode | None]], tok: Token) -> None:
        name = "subscript" if tok.kind == "_" else "superscript"
        arg = self.argument(tok, name)
        if not items or items[-1][0] is None or items[-1][0].kind == "space":
            items.append([MathNode("row", pos=tok.pos), None, None])
        slot = 1 if tok.kind == "_" else 2
        if items[-1][slot] is not None:
            raise MathError(f"double {name}, group it with braces", tok.pos)
        items[-1][slot] = arg

    def prime(self, items: list[list[MathNode | None]], tok: Token) -> None:
        if not items or items[-1][0] is None or items[-1][0].kind == "space":
            raise MathError("a prime needs a symbol before it", tok.pos)
        mark = MathNode("glyph", "ord", 0x2032, pos=tok.pos)
        current = items[-1][2]
        if current is None:
            items[-1][2] = mark
        elif current.kind == "row":
            items[-1][2] = MathNode("row", children=(*current.children, mark), pos=current.pos)
        else:
            items[-1][2] = MathNode("row", children=(current, mark), pos=current.pos)

    def argument(self, owner: Token, what: str) -> MathNode:
        tok = self.peek()
        if tok is None or tok.kind in ("}", "_", "^"):
            raise MathError(f"{what} needs an argument", owner.pos)
        if tok.kind == "{":
            self.take()
            return self.row(tok)
        return self.atom()

    def atom(self) -> MathNode:
        tok = self.take()
        if tok is None:
            raise MathError("unexpected end of formula", self.end_pos())
        if tok.kind == "{":
            return self.row(tok)
        if tok.kind in ("_", "^"):
            raise MathError(f"misplaced {tok.value}", tok.pos)
        if tok.kind == "}":
            raise MathError("unmatched }", tok.pos)
        if tok.kind == "chr":
            return self.character(tok)
        return self.command(tok)

    def character(self, tok: Token) -> MathNode:
        ch = tok.value
        if ch.isascii() and ch.isalpha():
            return MathNode("glyph", "ord", _letter_cp(ch), True, ch, pos=tok.pos)
        if ch.isascii() and ch.isdigit():
            return MathNode("glyph", "ord", ord(ch), pos=tok.pos)
        if ch in RAW:
            cp, cls = RAW[ch]
            return MathNode("glyph", cls, cp, pos=tok.pos)
        raise MathError(
            f"character {ch!r} is not in the notation subset. Valid: letters, digits, "
            "+ - = < > ( ) [ ] , ; : . / ! ? | ' and the commands of the subset",
            tok.pos,
        )

    def command(self, tok: Token) -> MathNode:
        name, pos = tok.value, tok.pos
        if name in SPACES:
            return MathNode("space", mu=SPACES[name], pos=pos)
        if name in GREEK_LOWER:
            return MathNode("glyph", "ord", GREEK_LOWER[name], True, name, pos=pos)
        if name in GREEK_UPPER:
            return MathNode("glyph", "ord", GREEK_UPPER[name], pos=pos)
        if name in SYMBOLS:
            cp, cls = SYMBOLS[name]
            return MathNode("glyph", cls, cp, pos=pos)
        if name in NAMED_OPS:
            glyphs = tuple(MathNode("glyph", "ord", ord(c), pos=pos) for c in name)
            return MathNode("row", "op", children=glyphs, pos=pos)
        if name in WORD_COMMANDS:
            return self.word(tok)
        if name in ("mathbb", "mathcal"):
            return self.alphabet(tok)
        if name in ACCENTS:
            return MathNode("accent", base=self.argument(tok, f"\\{name}"), accent=name, pos=pos)
        if name in REFUSED:
            raise MathError(
                f"command \\{name} is not allowed: {REFUSED[name]}", pos, self.text, name
            )
        raise MathError(
            f"unknown command \\{name}. Valid commands: {_valid_commands()}",
            pos,
            self.text,
            name,
        )

    def braced_text(self, tok: Token) -> tuple[str, Token]:
        """Read ``{word}`` after a command. Returns the word and its first token."""
        opener = self.take()
        if opener is None or opener.kind != "{":
            raise MathError(f"\\{tok.value} needs a braced argument", tok.pos)
        chars: list[str] = []
        prev = opener
        first = opener
        while True:
            cur = self.take()
            if cur is None:
                raise MathError("unclosed {", opener.pos)
            if cur.kind == "}":
                break
            if cur.kind in ("chr", "_") and (cur.kind == "_" or len(cur.value) == 1):
                if chars and cur.pos != prev.end:
                    raise MathError(f"\\{tok.value} takes one word, no spaces", cur.pos)
                chars.append(cur.value)
                prev = cur
                if len(chars) == 1:
                    first = cur
                continue
            raise MathError(f"\\{tok.value} takes one word of letters, digits, _ and ,", cur.pos)
        return "".join(chars), first

    def word(self, tok: Token) -> MathNode:
        text, _ = self.braced_text(tok)
        if not text or not WORD.fullmatch(text):
            raise MathError(
                f"\\{tok.value} takes one word of letters, digits, _ and , and not {text!r}",
                tok.pos,
            )
        glyphs = tuple(
            MathNode("glyph", "punct" if c == "," else "ord", UNDERSCORE if c == "_" else ord(c),
                     pos=tok.pos)
            for c in text
        )  # fmt: skip
        cls = "op" if tok.value == "operatorname" else "ord"
        return MathNode("row", cls, children=glyphs, pos=tok.pos)

    def alphabet(self, tok: Token) -> MathNode:
        text, _ = self.braced_text(tok)
        if len(text) != 1 or not ("A" <= text <= "Z"):
            raise MathError(f"\\{tok.value} takes one capital letter A-Z, not {text!r}", tok.pos)
        if tok.value == "mathbb":
            cp = BLACKBOARD_EXCEPTIONS.get(text, 0x1D538 + ord(text) - 65)
            return MathNode("glyph", "op" if text == "E" else "ord", cp, pos=tok.pos)
        return MathNode("glyph", "ord", SCRIPT_EXCEPTIONS.get(text, 0x1D49C + ord(text) - 65),
                        pos=tok.pos)  # fmt: skip


def _freeze(item: list[MathNode | None]) -> MathNode:
    base, sub, sup = item
    assert base is not None
    if sub is None and sup is None:
        return base
    return MathNode("scripts", base.cls, base=base, sub=sub, sup=sup, pos=base.pos)


#: Operator words that stand for ``\\operatorname`` before ``[`` or ``_``.
OPERATOR_WORDS = ("mean", "sum", "min", "max", "median")
_WORDS = "|".join(OPERATOR_WORDS)
_OPERATOR_BRACKET = re.compile(r"(?<![\\A-Za-z{])(" + _WORDS + r")\s*\[([^\[\]]*)\]")
_OPERATOR_SCRIPT = re.compile(r"(?<![\\A-Za-z{])(" + _WORDS + r")(?=_)")


def operator_words(text: str) -> str:
    """Write ``mean[d ∈ m]`` and ``mean_d`` as ``\\operatorname{mean}_{...}``.

    The words are ``mean``, ``sum``, ``min``, ``max`` and ``median``. They count
    as operators only before ``[`` or ``_``. The bracket names the dimensions,
    as the subscript does.
    """
    text = _OPERATOR_BRACKET.sub(lambda m: rf"\operatorname{{{m[1]}}}_{{{m[2]}}}", text)
    return _OPERATOR_SCRIPT.sub(lambda m: rf"\operatorname{{{m[1]}}}", text)


def parse(text: str) -> MathNode:
    """Parse notation text into a tree.

    Parameters
    ----------
    text
        The TeX-like subset of the math style, or a v0.2 formula
        with Unicode symbols.

    Returns
    -------
    MathNode
        A ``row`` node. Its ``source`` is ``text``.

    Raises
    ------
    MathError
        On a character or command outside the subset, or on a syntax error. The
        error has the position and, for a command, its name.
    """
    try:
        root = _Parser(operator_words(text)).row(None)
    except MathError as err:
        raise MathError(err.message, err.position, text, err.command) from None
    return MathNode("row", children=root.children, source=text)
