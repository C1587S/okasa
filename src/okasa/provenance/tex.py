"""Turn the TeX-like notation of a spec into plain one-line text for a terminal.

``\\sum_r`` becomes ``Σr``, ``W_{r,a}`` becomes ``W[r,a]``, ``V^{\\mathrm{hist}}``
becomes ``V^hist``. A one-letter script is written right after its base, a longer
one in brackets. The index of a word operator (``min_g``) is always in brackets.
The result is for reading, not for parsing.
"""

from __future__ import annotations

import re
import unicodedata

__all__ = ["tex_text"]

_GREEK = [
    "alpha",
    "beta",
    "gamma",
    "delta",
    "epsilon",
    "zeta",
    "eta",
    "theta",
    "iota",
    "kappa",
    "lambda",
    "mu",
    "nu",
    "xi",
    "omicron",
    "pi",
    "rho",
    "sigma",
    "tau",
    "upsilon",
    "phi",
    "chi",
    "psi",
    "omega",
]
_VARIANTS = {"varepsilon": "ε", "vartheta": "ϑ", "varrho": "ϱ", "varphi": "φ", "varsigma": "ς"}
_SYMBOLS = {
    "sum": "Σ", "prod": "∏", "int": "∫", "times": "×", "cdot": "·", "cap": "∩", "cup": "∪",
    "otimes": "⊗", "oplus": "⊕", "circ": "∘", "setminus": "∖", "pm": "±", "in": "∈",
    "notin": "∉", "subset": "⊂", "subseteq": "⊆", "to": "→", "rightarrow": "→", "mapsto": "↦",
    "leftarrow": "←", "gets": "←", "leftrightarrow": "↔", "Rightarrow": "⇒", "le": "≤",
    "leq": "≤", "ge": "≥", "geq": "≥", "ne": "≠", "neq": "≠", "approx": "≈", "equiv": "≡",
    "sim": "∼", "propto": "∝", "mid": "|", "bowtie": "⋈", "ldots": "…", "dots": "…",
    "cdots": "⋯", "forall": "∀", "exists": "∃", "infty": "∞", "partial": "∂", "nabla": "∇",
    "emptyset": "∅", "prime": "′", "{": "{", "}": "}", "langle": "⟨", "rangle": "⟩",
    "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉", "lvert": "|", "rvert": "|",
    "|": "‖", "max": "max", "min": "min", "exp": "exp", "log": "log", "arg": "arg",
    "quad": " ", "qquad": " ",
}  # fmt: skip
_SPACES = {",": "", ":": " ", ">": " ", ";": " ", "!": "", " ": " "}
_WORDS = ("mathrm", "operatorname", "mathit", "mathbf", "mathsf", "text")
_FONTS = ("mathbb", "mathcal")


def _greek(name: str) -> str | None:
    if name in _VARIANTS:
        return _VARIANTS[name]
    lower = name.lower()
    if lower not in _GREEK:
        return None
    case = "CAPITAL" if name[0].isupper() else "SMALL"
    try:
        return unicodedata.lookup(f"GREEK {case} LETTER {lower.upper()}")
    except KeyError:
        return None


class _Reader:
    def __init__(self, source: str) -> None:
        self.s = source
        self.i = 0

    def done(self) -> bool:
        return self.i >= len(self.s)

    def group(self) -> str:
        """Read one argument: a braced group, a command or one character."""
        while not self.done() and self.s[self.i] == " ":
            self.i += 1
        if self.done():
            return ""
        ch = self.s[self.i]
        if ch == "{":
            depth, start = 1, self.i + 1
            self.i += 1
            while not self.done() and depth:
                if self.s[self.i] == "\\":
                    self.i += 2
                    continue
                depth += {"{": 1, "}": -1}.get(self.s[self.i], 0)
                self.i += 1
            return _convert(self.s[start : self.i - 1])
        if ch == "\\":
            return self.command()
        self.i += 1
        return ch

    def command(self) -> str:
        self.i += 1  # the backslash
        if self.done():
            return ""
        match = re.match(r"[A-Za-z]+", self.s[self.i :])
        if match is None:
            ch = self.s[self.i]
            self.i += 1
            return _SPACES.get(ch, _SYMBOLS.get(ch, ch))
        name = match.group(0)
        self.i += len(name)
        if name in _WORDS:
            return self.group()
        if name in _FONTS:
            return self.group()
        if name in ("bar", "hat", "tilde"):
            mark = {"bar": "̄", "hat": "̂", "tilde": "̃"}[name]
            inner = self.group()
            return inner + mark if len(inner) == 1 else f"{name}({inner})"
        if name in ("left", "right", "big", "Big", "bigl", "bigr"):
            return ""
        greek = _greek(name)
        if greek is not None:
            return greek
        return _SYMBOLS.get(name, name)


def _script(text: str, mark: str) -> str:
    text = text.strip()
    if not text:
        return ""
    if len(text) == 1:
        return text if mark == "_" else f"^{text}"
    if mark == "_":
        return f"[{text}]"
    return f"^{text}" if re.fullmatch(r"[\w′]+", text) else f"^({text})"


def _convert(source: str) -> str:
    reader = _Reader(source)
    out: list[str] = []
    while not reader.done():
        ch = reader.s[reader.i]
        if ch in "_^":
            reader.i += 1
            text = _script(reader.group(), ch)
            # An index of a word operator is bracketed, whatever its length: min[g], not ming
            if ch == "_" and len(text) == 1 and re.search(r"[A-Za-z]{2}$", "".join(out)):
                text = f"[{text}]"
            out.append(text)
        elif ch == "\\":
            out.append(reader.command())
        elif ch == "{":
            out.append(reader.group())
        elif ch == "}":
            reader.i += 1
        else:
            out.append(ch)
            reader.i += 1
    return "".join(out)


def tex_text(source: str | None) -> str:
    """Plain text of a notation source. Text that is not notation passes through."""
    if not source:
        return ""
    # A word with an underscore inside, such as inverted_cdf, is a name, not a subscript
    source = re.sub(r"(?<=[A-Za-z]{2})_(?=[A-Za-z]{2})", "\x00", source)
    text = _convert(source).replace("-", "−").replace("\x00", "_")
    text = re.sub(r"\s*([=≤≥≠→←∈×·∘])\s*", r" \1 ", text)
    text = re.sub(r"\s*,\s*", ", ", text) if "[" not in text else text
    return re.sub(r"\s+", " ", text).strip()
