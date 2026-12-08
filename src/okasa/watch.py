"""Redraw a view when its config or spec changes: ``okasa plan|show|render … --watch``.
This module is internal.

The loop reads file times, so it needs no server and no extra package. It runs
the command once, prints one status line on standard error, and runs it again
each time a watched file changes. On a terminal the screen is cleared before a
text view is redrawn. Ctrl-C stops it.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO

__all__ = ["sidecar_path", "signature", "status_line", "watch", "watched_paths", "write_sidecar"]

_CLEAR = "\x1b[2J\x1b[H"
#: A folder (a Zarr store) is read up to this many entries deep for its times.
_MAX_ENTRIES = 2000


def watched_paths(args: argparse.Namespace) -> list[Path]:
    """The files a command reads that the person edits: the target, the call file, bound files."""
    found: list[str] = []
    for name in ("spec", "config", "target", "call"):
        value = getattr(args, name, None)
        if isinstance(value, str) and value not in ("-", ""):
            found.append(value)
    for pair in getattr(args, "bind", None) or []:
        _, _, path = str(pair).partition("=")
        if path:
            found.append(path)
    return [Path(p) for p in dict.fromkeys(found)]


def _stamp(path: Path) -> tuple[int, int] | None:
    try:
        info = path.stat()
    except OSError:
        return None
    if not path.is_dir():
        return (info.st_mtime_ns, info.st_size)
    latest, count = info.st_mtime_ns, 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            count += 1
            if count > _MAX_ENTRIES:
                return (latest, count)
            try:
                latest = max(latest, Path(root, name).stat().st_mtime_ns)
            except OSError:
                continue
    return (latest, count)


def signature(paths: Iterable[Path]) -> tuple[tuple[int, int] | None, ...]:
    """The modification time and size of each path. A missing file is ``None``."""
    return tuple(_stamp(p) for p in paths)


def status_line(
    paths: Sequence[Path], *, when: datetime, output: str | None = None, error: str | None = None
) -> str:
    """One status line: what is watched, and what happened last."""
    head = "watching " + ", ".join(p.name for p in paths)
    clock = when.strftime("%H:%M:%S")
    if error is not None:
        message = " ".join(str(error).split())
        return f"{head} · error {clock}: {message} · last good view above"
    if output is not None and output != "-":
        return f"{head} · wrote {Path(output).name} {clock} · Ctrl-C stops"
    return f"{head} · redrawn {clock} · Ctrl-C stops"


def sidecar_path(page: str | Path) -> Path:
    """The sidecar of a watched page: ``fig.html`` has ``fig.html.watch.js``."""
    page = Path(page)
    return page.with_name(page.name + ".watch.js")


def write_sidecar(page: str | Path, line: str, *, stamp: int, error: bool) -> Path:
    """Write the file that the page polls, next to the page.

    A page opened from ``file://`` cannot ``fetch`` a sibling file, but it can load a script
    that sits beside it. The script sets ``window.__okasaWatch`` to the status line and a
    stamp. The stamp counts good writes of the page. The page reloads when the stamp changes.
    On an error the stamp stays and only the line changes, so the last good figure stays.
    """
    import json

    path = sidecar_path(page)
    data = {"stamp": stamp, "line": line, "error": error}
    text = (
        "window.__okasaWatch="
        + json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
        + ";\n"
    )
    path.write_text(text, encoding="utf-8")
    return path


def watch(
    args: argparse.Namespace,
    run: Callable[[argparse.Namespace], int],
    *,
    interval: float = 0.5,
    status: TextIO | None = None,
    screen: TextIO | None = None,
    cycles: int | None = None,
    sleep: Callable[[float], Any] = time.sleep,
    now: Callable[[], datetime] = datetime.now,
) -> int:
    """Run ``run(args)``, then again after each change of a watched file.

    Parameters
    ----------
    status
        Where the status line goes. Default: standard error, so a text view on
        standard output stays clean.
    screen
        The stream of the view. On a terminal it is cleared before each redraw.
    cycles
        Stop after this many checks. ``None`` runs until Ctrl-C. Tests set it.

    Returns 0 when stopped, or the exit code of the last run when ``cycles`` ends it.
    """
    status = status if status is not None else sys.stderr
    screen = screen if screen is not None else sys.stdout
    paths = watched_paths(args)
    if not paths:
        raise ValueError("--watch needs a file to watch: a spec, a config or a plan")
    output = getattr(args, "output", None)
    clear = output in (None, "-") and screen.isatty()
    is_page = (
        getattr(args, "html", False) is True
        or getattr(args, "format", None) == "html"
        or str(output).lower().endswith((".html", ".htm"))
    )
    page = output if isinstance(output, str) and output != "-" and is_page else None
    good = 0

    def once() -> int:
        nonlocal good
        if clear:
            screen.write(_CLEAR)
            screen.flush()
        error: str | None = None
        try:
            code = int(run(args))
            if code != 0:
                error = f"exit {code}"
        except (ValueError, FileNotFoundError, ImportError, KeyError, OSError) as failure:
            code, error = 2, str(failure.args[0] if failure.args else failure)
        line = status_line(paths, when=now(), output=output, error=error)
        status.write(line + "\n")
        status.flush()
        if page is not None:
            good += 0 if error is not None else 1
            write_sidecar(page, line, stamp=good, error=error is not None)
        return code

    last = signature(paths)
    code = once()
    done = 0
    try:
        while cycles is None or done < cycles:
            sleep(interval)
            done += 1
            current = signature(paths)
            if current != last:
                last = current
                code = once()
    except KeyboardInterrupt:
        status.write("\n")
        return 0
    return code
