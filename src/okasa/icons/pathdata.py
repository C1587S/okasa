"""SVG path data: read it into absolute segments, move and scale it, write it back.

Icons are normalized to the grid, so every coordinate of a path is
mapped. Reading also checks the data: only commands and numbers, every
command complete, every number finite.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable

__all__ = ["Segment", "map_path", "parse_path", "write_path"]

#: One absolute segment: a command among ``M L C S Q T A Z`` and its numbers.
Segment = tuple[str, tuple[float, ...]]

_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
_NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_SPACE = re.compile(r"[\s,]*")
_POINTS = {"M": (0,), "L": (0,), "C": (0, 2, 4), "S": (0, 2), "Q": (0, 2), "T": (0,), "A": (5,)}


class _Reader:
    def __init__(self, text: str) -> None:
        self.text = text
        self.pos = 0

    def skip(self) -> None:
        match = _SPACE.match(self.text, self.pos)
        self.pos = match.end() if match else self.pos

    def done(self) -> bool:
        self.skip()
        return self.pos >= len(self.text)

    def number(self, command: str) -> float:
        self.skip()
        match = _NUMBER.match(self.text, self.pos)
        if match is None:
            raise ValueError(self._where(f"a number for {command!r} is missing or bad"))
        self.pos = match.end()
        value = float(match.group())
        if not math.isfinite(value):
            raise ValueError(self._where(f"{match.group()!r} is not a finite number"))
        return value

    def flag(self, command: str) -> float:
        self.skip()
        char = self.text[self.pos : self.pos + 1]
        if char not in ("0", "1"):
            raise ValueError(self._where(f"an arc flag of {command!r} must be 0 or 1"))
        self.pos += 1
        return float(char)

    def _where(self, what: str) -> str:
        return f"path data at character {self.pos + 1}: {what}"


def parse_path(d: str) -> list[Segment]:
    """Read path data into absolute segments.

    ``H`` and ``V`` become ``L``. Relative commands become absolute. ``S``
    and ``T`` stay, with absolute points, so their reflected control point
    keeps its meaning under a uniform scale and a shift.

    Raises
    ------
    ValueError
        When the data does not start with ``M``, holds another character than
        commands, numbers, spaces and commas, ends inside a command, or holds a
        number that is not finite. The message gives the character position.
    """
    reader = _Reader(d)
    out: list[Segment] = []
    command: str | None = None
    x = y = start_x = start_y = 0.0
    while not reader.done():
        char = d[reader.pos]
        if char.isalpha():
            if char.upper() not in _ARGS:
                raise ValueError(reader._where(f"unknown command {char!r}"))
            command = char
            reader.pos += 1
        elif command is None or command in "Zz":
            raise ValueError(reader._where("numbers must follow a command"))
        if not out and command not in "Mm":
            raise ValueError("path data must start with M")
        upper = command.upper()
        if upper == "Z":
            out.append(("Z", ()))
            x, y = start_x, start_y
            continue
        args = [
            reader.flag(command) if upper == "A" and i in (3, 4) else reader.number(command)
            for i in range(_ARGS[upper])
        ]
        relative = command.islower()
        if upper == "H":
            x = x + args[0] if relative else args[0]
            out.append(("L", (x, y)))
            continue
        if upper == "V":
            y = y + args[0] if relative else args[0]
            out.append(("L", (x, y)))
            continue
        if relative:
            for i in _POINTS[upper]:
                args[i] += x
                args[i + 1] += y
        out.append((upper, tuple(args)))
        x, y = args[-2], args[-1]
        if upper == "M":
            start_x, start_y = x, y
            command = "l" if relative else "L"  # later pairs of a moveto are lines
    return out


def map_path(
    segments: list[Segment], point: Callable[[float, float], tuple[float, float]], scale: float
) -> list[Segment]:
    """Map every point with ``point`` and scale arc radii by ``scale``.

    ``point`` must be a uniform positive scale and a shift, so arcs keep their
    rotation and flags.
    """
    out: list[Segment] = []
    for command, args in segments:
        values = list(args)
        for i in _POINTS.get(command, ()):
            values[i], values[i + 1] = point(values[i], values[i + 1])
        if command == "A":
            values[0], values[1] = abs(values[0]) * scale, abs(values[1]) * scale
        out.append((command, tuple(values)))
    return out


def write_path(segments: list[Segment], number: Callable[[float], str]) -> str:
    """Write segments as path data, each number written with ``number``."""
    parts: list[str] = []
    for command, args in segments:
        if command == "A":
            texts = [number(v) for v in args[:3]] + [str(int(args[3])), str(int(args[4]))]
            texts += [number(v) for v in args[5:]]
        else:
            texts = [number(v) for v in args]
        parts.append(command + " ".join(texts))
    return " ".join(parts)
