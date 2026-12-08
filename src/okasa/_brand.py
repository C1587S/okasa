"""Okasa terminal mark: the block toad in dark gold.

Three forms, chosen by what the output stream can show:
  banner()  the full toad, for `okasa --version` and `okasa` with no command
  header()  a two-row mini toad beside the name, for the top of command output
  plain     `okasa <version>`, when stdout is not a terminal (pipes, CI, scripts)

Color follows rich: NO_COLOR and TERM=dumb turn it off. Without UTF-8 the
block glyphs are replaced by an ASCII toad.
"""

from __future__ import annotations

import sys

from rich.console import Console, Group, RenderableType
from rich.padding import Padding
from rich.text import Text

BG = "#292419"  # dark gold ground
FG = "#D4AF37"  # gold pigment

TOAD = (
    "  ▄          ▄  ",
    "  ▐▌  ▗▄▄▖  ▐▌  ",
    "   ▀▜▙▛▀▀▜▟▛▀   ",
    "     █ ▗▖ ▛     ",
    "   ▗▄▛▙▖▗▟▜▄▖   ",
    "  ▐▛   ▀▀   ▜▌  ",
    " ▗█          █▖ ",
)
MINI = (" ▝▙▄▟▘ ", " ▗▛▀▜▖ ")

TOAD_ASCII = (
    r" \|/      \|/ ",
    r"    \ .-. /   ",
    r"     ( @ )    ",
    r"    / '-' \   ",
    r" /|\      /|\ ",
)
MINI_ASCII = (r"\(@)/", "")

MIN_WIDTH = 24  # below this the banner falls back to the header


def _unicode(console: Console) -> bool:
    return console.encoding.lower().replace("-", "").startswith("utf")


def _block(lines: tuple[str, ...], pad: tuple[int, int]) -> RenderableType:
    width = max(map(len, lines))
    art = Text("\n".join(line.ljust(width) for line in lines), style=f"{FG} on {BG}")
    return Padding(art, pad, style=f"on {BG}", expand=False)


def _name(version: str) -> Text:
    text = Text()
    text.append("okasa", style="bold")
    text.append(f"  v{version}", style="dim")
    return text


def banner(version: str, console: Console) -> RenderableType:
    if console.width < MIN_WIDTH:
        return header(version, console)
    if not _unicode(console):
        art = Text("\n".join(TOAD_ASCII), style=FG)
        return Group(art, Text(), _name(version))
    return Group(_block(TOAD, (1, 2)), Text(), _name(version))


def header(version: str, console: Console, command: str = "") -> RenderableType:
    top, bottom = MINI if _unicode(console) else MINI_ASCII
    style = f"{FG} on {BG}" if _unicode(console) else f"bold {FG}"
    # Only the mini toad sits on the ground. Text + Text would carry its style to the name.
    first = Text()
    first.append(top, style=style)
    first.append("  ")
    first.append_text(_name(version))
    if not bottom and not command:
        return first
    second = Text()
    second.append(bottom, style=style)
    second.append("  " if bottom else " " * (len(top) + 2))
    second.append(command, style="dim")
    return Group(first, second)


def stdout_console() -> Console:
    """The console on standard output. A pipe is never a terminal, even with ``FORCE_COLOR``."""
    return Console(force_terminal=False) if not sys.stdout.isatty() else Console()


def print_version(version: str, console: Console | None = None) -> None:
    """`okasa --version`. Plain text when piped, so scripts can parse it."""
    console = console or stdout_console()
    if not console.is_terminal:
        print(f"okasa {version}")
        return
    console.print(banner(version, console))
