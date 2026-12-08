"""The text views of ``okasa needs``, ``who-needs`` and ``orphans``.

Printing only. Each view reads a :class:`~okasa.provenance.needs.NeedsReport`. None of
them prints a command a shell could run, and none prints an absolute path.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from okasa.provenance.needs import (
    NO_BASE,
    NOT_FOUND_UNDER,
    FileEntry,
    NeedsReport,
    Reference,
    limit_text,
)
from okasa.provenance.text import human_bytes

__all__ = ["render"]

#: The path column wraps at ``/`` past this width, as ``okasa show`` wraps its shape column.
_WRAP = 57


def render(report: NeedsReport) -> str:
    """The text view of the report of one command."""
    if report.command == "needs":
        return _needs(report)
    if report.command == "who-needs":
        return _who(report)
    return _orphans(report)


# ------------------------------------------------------------------ pieces


def _plural(count: int, word: str, many: str | None = None) -> str:
    return f"{count} {word if count == 1 else many or word + 's'}"


def _hashes(report: NeedsReport) -> str:
    if report.no_hash:
        return "hashes off"
    if report.hash_limit is None:
        return "no hash limit"
    return f"hashes up to {limit_text(report.hash_limit)}"


def _wrap(path: str, width: int = _WRAP) -> list[str]:
    """Break a path after a ``/`` so that each line fits, where it can."""
    lines: list[str] = []
    rest = path
    while len(rest) > width:
        cut = rest[:width].rfind("/") + 1 or width
        lines.append(rest[:cut])
        rest = rest[cut:]
    return [*lines, rest]


def _steps(entry: FileEntry) -> str:
    parts = []
    if entry.writes:
        parts.append("writes " + ", ".join(entry.writes))
    if entry.reads:
        parts.append("reads " + ", ".join(entry.reads))
    return ", ".join(parts) or "-"


def _grid(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    """A table of cells, columns left aligned."""
    cells = [list(header), *map(list, rows)]
    widths = [max(len(r[i]) for r in cells) for i in range(len(header))]
    out = []
    for r in cells:
        out.append("  " + "  ".join(c.ljust(widths[i]) for i, c in enumerate(r)).rstrip())
    return out


def _incomplete(report: NeedsReport) -> list[str]:
    if not report.incomplete:
        return []
    return ["INCOMPLETE LIST", *(f"  {item.text}" for item in report.incomplete)]


# ------------------------------------------------------------------ needs


def _state(report: NeedsReport) -> str:
    entry = report.plans[0]
    if entry.complete is None:
        return "completeness not stated"
    if entry.complete:
        return "list incomplete" if report.incomplete else "complete"
    return f"incomplete, {_plural(entry.gaps, 'gap')}"


def _needs(report: NeedsReport) -> str:
    entry = report.plans[0]
    head = [report.target, entry.source or "", entry.tool or "", _state(report)]
    lines = ["needs · " + " · ".join(h for h in head if h)]
    lines += _incomplete(report)
    lines.append(f"{_base_text(report)} · {_hashes(report)}")
    lines.append("")
    lines += _needs_table(report.files)
    lines += ["", _needs_footer(report)]
    return "\n".join(lines) + "\n"


def _base_text(report: NeedsReport) -> str:
    kind = report.base
    if kind is None:
        return "no base folder for relative paths. Pass --root DIR"
    if kind == "--root":
        return f"paths from {report.base_folder}, given with --root"
    if kind == "document root":
        return "paths from the document's root, which is not shown"
    return f"paths from {report.base_folder}, confirmed by the hash of {report.base_file}"


def _needs_table(files: Sequence[FileEntry]) -> list[str]:
    if not files:
        return ["  no file named"]
    role_w = max(len("role"), *(len(f.role) for f in files))
    wrapped = [_wrap(f.path) for f in files]
    path_w = max(len("path"), *(len(line) for w in wrapped for line in w))
    steps_w = max(len("steps"), *(len(_steps(f)) for f in files))
    indent = 2 + role_w + 2
    out = [f"  {'role':<{role_w}}  {'path':<{path_w}}  {'steps':<{steps_w}}  {'hash':<8}  status"]
    for entry, lines in zip(files, wrapped, strict=True):
        sha = entry.sha256[:8] if entry.sha256 else "-"
        where = _unfound(entry)  # not under a base okasa chose: the footer says where it looked
        out.append(
            f"  {entry.role:<{role_w}}  {lines[0]:<{path_w}}  {_steps(entry):<{steps_w}}  "
            f"{sha:<8}  {'not found' if where else entry.status}"
        )
        out += [" " * indent + line for line in lines[1:]]
        reason = None if entry.reason == NO_BASE or where else entry.reason
        details = [
            entry.pattern,
            reason,
            f"needed through {entry.via}" if entry.via else None,
        ]
        out += [" " * (indent + 2) + d for d in details if d]
    return out


def _unfound(entry: FileEntry) -> bool:
    """Whether the file is not under a base folder that okasa chose itself."""
    return entry.status == "missing" and (entry.reason or "").startswith(NOT_FOUND_UNDER)


def _needs_footer(report: NeedsReport) -> str:
    counts = report.counts
    total = len(report.files)
    parts = [f"{counts.present} present"]
    unfound = sum(1 for f in report.files if _unfound(f))
    if counts.missing - unfound:
        parts.append(f"{counts.missing - unfound} missing")
    if unfound:
        parts.append(f"{unfound} not found under {report.base_folder}")
    if counts.differs:
        parts.append(f"{counts.differs} differ in hash")
    if counts.not_checked:
        parts.append(f"{counts.not_checked} not checked")
    word = "path" if any(f.reason == "a folder" for f in report.files) else "file"
    text = f"{_plural(total, word)}: {', '.join(parts)}."
    if unfound:
        text += " Pass --root DIR."
    if not report.complete:
        text += " The list is incomplete."
    for note in report.notes:
        text += " " + (note if note.endswith(".") else note + ".")
    return text


# ------------------------------------------------------------------ who-needs


def _reasons(report: NeedsReport) -> str:
    if not report.skipped:
        return "0 skipped"
    counts = Counter(s.reason for s in report.skipped)
    detail = ", ".join(f"{n} {reason}" for reason, n in sorted(counts.items()))
    return f"{len(report.skipped)} skipped ({detail})"


def _read_line(report: NeedsReport) -> str:
    read = sum(p.read for p in report.plans)
    text = f"{_plural(read, 'plan')} read under {', '.join(report.searched)}"
    unread = len(report.plans) - read
    if unread:
        text += f" · {unread} not read"
    return f"{text} · {_reasons(report)}"


def _who(report: NeedsReport) -> str:
    lines = _incomplete(report)
    lines += [f"who-needs · {report.target} · {_read_line(report)}", ""]
    firsts = [r for r in report.references if r.match != "same name only"]
    hints = [r for r in report.references if r.match == "same name only"]
    if firsts:
        lines += _who_table(firsts, "")
    if hints:
        lines += ["SAME NAME ONLY", *_who_table(hints, " · not a reference")]
    if not report.references:
        lines.append("  no plan references this file")
    lines += ["", _who_footer(report, len({r.plan for r in firsts}))]
    return "\n".join(lines) + "\n"


def _who_table(rows: Sequence[Reference], suffix: str) -> list[str]:
    cells = [[r.plan, r.role, _steps(r), r.match + suffix] for r in rows]
    return _grid(["plan", "role", "steps", "match"], cells)


def _who_footer(report: NeedsReport, referencing: int) -> str:
    if referencing:
        verb = "references" if referencing == 1 else "reference"
        parts = [f"{_plural(referencing, 'plan')} {verb} it."]
    else:
        parts = ["No plan references it."]
    incomplete = {i.plan: i for i in report.incomplete}
    unread = [p for p in report.plans if not p.read]
    partial = [p for p in report.plans if p.read and p.label in incomplete]
    if partial:
        kinds = sorted(
            {i.kind for i in report.incomplete if i.plan in {p.label for p in partial}}
            - {"tree-leaf", "pattern"}
        )
        verb = "is" if len(partial) == 1 else "are"
        parts.append(f"{_plural(len(partial), 'plan')} {verb} incomplete ({', '.join(kinds)}).")
    if unread:
        verb = "was" if len(unread) == 1 else "were"
        parts.append(f"{_plural(len(unread), 'plan')} {verb} not read.")
    parts.append(f"Exit {1 if not report.certain else 0}.")
    return " ".join(parts)


# ------------------------------------------------------------------ orphans


def _orphans_lead(report: NeedsReport) -> list[str]:
    read = [p for p in report.plans if p.read]
    partial = {i.plan for i in report.incomplete} & {p.label for p in read}
    unread = len(report.plans) - len(read)
    if not report.incomplete:
        return []
    if partial:
        verb = "is" if len(partial) == 1 else "are"
        first = (
            f"INCOMPLETE: {len(partial)} of {len(read)} plans read {verb} incomplete, "
            "so a file listed here may still be needed."
        )
    else:
        first = (
            f"INCOMPLETE: {_plural(unread, 'plan')} could not be read, "
            "so a file listed here may still be needed."
        )
    return [first, *(f"  {item.text}" for item in report.incomplete), ""]


def _orphans(report: NeedsReport) -> str:
    lines = _orphans_lead(report)
    lines.append(f"FILES THAT NO KNOWN PLAN REFERENCES · in {report.target}")
    if report.unreferenced:
        rows = []
        for item in report.unreferenced:
            note = "no known plan references it"
            if item.same_name:
                note += f". Same name as a file of {', '.join(item.same_name)}"
            rows.append([item.path, human_bytes(item.size), note])
        lines += _grid(["path", "size", "note"], rows)
    else:
        lines.append("  nothing listed")
    read = sum(p.read for p in report.plans)
    partial = len({i.plan for i in report.incomplete} & {p.label for p in report.plans if p.read})
    unread = len(report.plans) - read
    lines += [
        "",
        f"{_plural(read, 'plan')} read, {partial} incomplete, {unread} not read. "
        f"{_plural(report.unmatched_records, 'record')} unmatched for a private or unresolvable "
        f"path. {_plural(report.above_limit, 'file')} above the hash limit matched by path only.",
        "okasa deletes nothing. A file listed here may be needed by a run with no plan, "
        "or by a step a plan does not state.",
    ]
    return "\n".join(lines) + "\n"
