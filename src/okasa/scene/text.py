"""Approximate text measurement without font files.

Layouts need text widths to place labels. Fonts are not available at build
time, so widths are estimated from character classes. The estimate is a little
generous, which keeps labels from touching.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar

__all__ = ["ellipsize", "measured_as", "text_width", "wrap"]

_NARROW = set("iljI.,:;'|!·()[]{} ftr\"`")
_WIDE = set("mwMW@%ΣΔ⊕⋈→↔←∩≥≤…—")
_MID_CAPS = set("ABCDEFGHJKLNOPQRSTUVXYZ&")

_FAMILY_SCALE = {"sans": 1.0, "serif": 0.94, "math": 0.94, "mono": 1.0}

#: Families measured as another family while a scene is built. See measured_as.
_MEASURED_AS: ContextVar[Mapping[str, str] | None] = ContextVar("measured_as", default=None)


@contextmanager
def measured_as(families: Mapping[str, str]) -> Iterator[None]:
    """Measure the text of some families as other families inside the block.

    A theme may draw a family with another stack. The terminal themes draw
    ``sans`` with their mono stack, so ``measured_as({"sans": "mono"})`` makes
    every estimate of the block follow the font that is drawn.
    """
    token = _MEASURED_AS.set(dict(families))
    try:
        yield
    finally:
        _MEASURED_AS.reset(token)


#: Advance widths of a Times-like serif in em, for the family ``times`` (the patent theme).
_TIMES_LOWER = dict(
    zip(
        "abcdefghijklmnopqrstuvwxyz",
        map(
            int,
            [
                "444",
                "500",
                "444",
                "500",
                "444",
                "333",
                "500",
                "500",
                "278",
                "278",
                "500",
                "278",
                "778",
                "500",
                "500",
                "500",
                "500",
                "333",
                "389",
                "278",
                "500",
                "500",
                "722",
                "500",
                "500",
                "444",
            ],
        ),
        strict=True,
    )
)
_TIMES_UPPER = dict(
    zip(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
        map(
            int,
            [
                "722",
                "667",
                "667",
                "722",
                "611",
                "556",
                "722",
                "722",
                "333",
                "389",
                "722",
                "611",
                "889",
                "722",
                "722",
                "556",
                "722",
                "667",
                "556",
                "611",
                "722",
                "722",
                "944",
                "722",
                "722",
                "611",
            ],
        ),
        strict=True,
    )
)
_TIMES_OTHER = {
    " ": 250,
    ".": 250,
    ",": 250,
    ":": 278,
    ";": 278,
    "-": 333,
    "_": 500,
    "/": 278,
    "(": 333,
    ")": 333,
    "[": 333,
    "]": 333,
    "·": 250,
    "×": 564,
    "=": 564,
    "+": 564,
    "−": 564,
    "<": 564,
    ">": 564,
    "'": 180,
}
#: Slack for a fallback serif a little wider than the one the stack names.
_TIMES_SLACK = 1.05


def _times_em(ch: str) -> float:
    for table in (_TIMES_LOWER, _TIMES_UPPER, _TIMES_OTHER):
        if ch in table:
            return table[ch] / 1000.0
    if ch.isdigit():
        return 0.5
    return 0.5 if ord(ch) < 0x2E80 else 1.0


def _char_em(ch: str) -> float:
    if ch in _NARROW:
        return 0.30
    if ch in _WIDE:
        return 0.88
    if ch in _MID_CAPS:
        return 0.68
    if ch.isdigit():
        return 0.60
    if ord(ch) > 0x2E80:  # wide scripts
        return 1.0
    return 0.56


def text_width(
    text: str,
    size: float,
    family: str = "sans",
    weight: int = 400,
    letter_spacing: float = 0.0,
) -> float:
    """Estimate the width of a line of text in pixels.

    Parameters
    ----------
    size
        Font size in pixels.
    family
        ``sans``, ``serif``, ``math``, ``times`` or ``mono``. Mono uses 0.6 em per character.
    letter_spacing
        Extra space per character in em.
    """
    if not text:
        return 0.0
    family = (_MEASURED_AS.get() or {}).get(family, family)
    if family == "mono":
        em = 0.602 * len(text)
    elif family == "times":
        em = sum(_times_em(ch) for ch in text) * _TIMES_SLACK
        if weight >= 600:
            em *= 1.05
    else:
        em = sum(_char_em(ch) for ch in text) * _FAMILY_SCALE.get(family, 1.0)
        if weight >= 600:
            em *= 1.05
    em += letter_spacing * len(text)
    return em * size


def ellipsize(
    text: str, max_width: float, size: float, family: str = "sans", weight: int = 400
) -> str:
    """Shorten text with an ellipsis so that it fits a width."""
    if text_width(text, size, family, weight) <= max_width:
        return text
    cut = text
    while cut and text_width(cut + "…", size, family, weight) > max_width:
        cut = cut[:-1]
    return (cut.rstrip() + "…") if cut else "…"


_BREAK_AFTER = "-_/.·×,"


def _pieces(word: str, max_width: float, size: float, family: str, weight: int) -> list[str]:
    """Split one word that is wider than a line into parts that fit."""
    if text_width(word, size, family, weight) <= max_width:
        return [word]
    parts: list[str] = []
    current = ""
    for ch in word:
        candidate = current + ch
        if current and text_width(candidate, size, family, weight) > max_width:
            cut = max((current.rfind(b) for b in _BREAK_AFTER), default=-1)
            if 0 <= cut < len(current) - 1:  # prefer a natural break point
                parts.append(current[: cut + 1])
                current = current[cut + 1 :] + ch
            else:
                parts.append(current)
                current = ch
        else:
            current = candidate
    if current:
        parts.append(current)
    return parts


def wrap(
    text: str,
    max_width: float,
    size: float,
    family: str = "sans",
    weight: int = 400,
    max_lines: int | None = None,
) -> list[str]:
    """Break text into lines that fit a width.

    A word that is wider than the line is split, at a hyphen, an underscore, a
    slash or a dot when it has one. Nothing is dropped. With ``max_lines`` the
    last line ends with an ellipsis when text is left over.
    """
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = ""
    for word in words:
        parts = _pieces(word, max_width, size, family, weight)
        for index, part in enumerate(parts):
            glue = " " if (current and index == 0) else ""
            candidate = f"{current}{glue}{part}"
            if not current or text_width(candidate, size, family, weight) <= max_width:
                current = candidate
            else:
                lines.append(current)
                current = part
    lines.append(current)
    if max_lines is not None and len(lines) > max_lines:
        kept = lines[:max_lines]
        last = kept[-1].rstrip("…")
        kept[-1] = ellipsize(last + " …", max_width, size, family, weight)
        if not kept[-1].endswith("…"):
            kept[-1] += "…"
        return kept
    return lines
