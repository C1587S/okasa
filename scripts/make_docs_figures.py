"""Regenerate the figures and the generated tables of the reference docs.

Run it from anywhere: ``python scripts/make_docs_figures.py``. It writes the
figures into ``docs/reference/figures/`` and fills the blocks between
``<!-- generated: NAME -->`` and ``<!-- /generated -->`` in the pages. Nothing
is edited by hand. Run it again after a layout changes. ``--check`` writes
nothing and exits 1 when a figure or a block is out of date.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import re
import sys
import warnings
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
OUT = DOCS / "reference" / "figures"

TUTORIAL = "docs/tutorial"
MONTHLY = f"{TUTORIAL}/monthly.yaml"
TOWNS = f"{TUTORIAL}/towns.yaml"
STATIONS = f"{TUTORIAL}/stations.yaml"

THEMES = (
    "paper",
    "print",
    "dark",
    "schema",
    "math",
    "terminal-bricks",
    "terminal-tui",
    "terminal-scope",
    "blueprint",
    "patent",
)

#: Figures made by the command line. File name, then the arguments of ``okasa``.
COMMANDS: dict[str, list[str]] = {
    **{
        f"theme-{name}.svg": ["render", MONTHLY, "--theme", name, "--detail", "minimal"]
        for name in THEMES
    },
    "schema-towns.svg": ["render", TOWNS, "--theme", "schema", "--detail", "minimal"],
    "schema-towns-track.svg": [
        "render",
        TOWNS,
        "--theme",
        "schema",
        "--detail",
        "minimal",
        "-O",
        "track=dim:town",
    ],
    "notation-towns.svg": ["render", TOWNS, "--theme", "math", "--detail", "minimal"],
    "preset-nature-2col-sankey.svg": [
        "render",
        STATIONS,
        "--layout",
        "sankey",
        "--preset",
        "nature-2col",
    ],
    "icons-geometric.svg": ["icons", "sheet", "--pack", "geometric"],
    "icons-storms.svg": ["icons", "sheet", "--pack", "examples/icon_pack_storms"],
}

#: The six examples of ``docs/notation.md``. Source text, as written in a spec.
EXAMPLES: tuple[str, ...] = (
    r"y_{a,t} = \sum_r W_{r,a}\, x_{r,t}",
    r"x \in \mathbb{R}^{r\times t\times g}",
    r"S^{\omega}_{q;\,b,g}\circ\operatorname{mean}_{t\in w}",
    r"\mathbb{E}[\eta]\approx\bar{x}'",
    r"c^{\mathrm{cc}},\ c^{\mathrm{nc}}",
    "y[a,…] = Σᵣ W[r,a] · x[r,…]",
)


def run(argv: list[str], out: Path | None = None) -> str:
    """Run ``okasa`` with arguments, write standard output to ``out`` when given, return it."""
    from okasa.cli import main

    if out is not None:
        argv = [*argv, "-o", str(out)]
    buffer = io.StringIO()
    with warnings.catch_warnings(), contextlib.redirect_stdout(buffer):
        warnings.simplefilter("ignore")
        with contextlib.redirect_stderr(io.StringIO()):
            code = main(argv)
    if code not in (0, 1):
        raise SystemExit(f"okasa {' '.join(argv)} exited with {code}")
    return buffer.getvalue()


def notation_sheet() -> str:
    """Return an SVG with each example of notation, its source and its typeset form."""
    from okasa.backends.svg import to_svg
    from okasa.math import parse, to_items, typeset
    from okasa.scene.primitives import Scene, Text
    from okasa.themes import load_theme

    theme = load_theme("math")
    scene = Scene(theme=theme, title="Six examples of notation", background="#FFFFFF")
    y = 40.0
    for source in EXAMPLES:
        scene.add(Text(24, y, source, size=12, fill=theme.colors.muted, family="mono"))
        box = typeset(parse(source), size=20.0)
        for item in to_items(box, 24, y + 34, fill=theme.colors.ink):
            scene.add(item)
        y += 78.0
    scene.width = 640.0
    scene.height = y - 8
    return to_svg(scene, id_prefix="notation-examples")


# ---------------------------------------------------------------- generated blocks


def block_vocab() -> str:
    """One table per kind of concept, from ``okasa.vocab``."""
    from okasa.vocab import KINDS, vocabulary

    parts: list[str] = []
    heads = {"data": "Data", "operation": "Operation", "domain": "Domain"}
    for kind in KINDS:
        rows = [c for c in vocabulary().values() if c.kind == kind]
        parts.append(f"### {heads[kind]} ({len(rows)})\n")
        parts.append("| Id | Meaning | Aliases | Formats |\n| --- | --- | --- | --- |")
        for c in rows:
            aliases = ", ".join(f"`{a}`" for a in c.aliases)
            formats = ", ".join(f"`{f}`" for f in c.formats)
            parts.append(f"| `{c.id}` | {c.title} | {aliases} | {formats} |")
        parts.append("")
    return "\n".join(parts).rstrip("\n")


def block_commands() -> str:
    """The commands of the notation subset, from the tables of ``okasa.math.parse``."""
    import importlib

    p = importlib.import_module("okasa.math.parse")

    def cmds(names: list[str]) -> str:
        return " ".join(f"`\\{n}`" for n in names)

    by_class: dict[str, list[str]] = {}
    for name, (_, cls) in p.SYMBOLS.items():
        if name.isalpha():
            by_class.setdefault(cls, []).append(name)
    rows = [
        ("Greek, italic", cmds(list(p.GREEK_LOWER))),
        ("Greek, upright", cmds(list(p.GREEK_UPPER))),
        ("Large operators", cmds(by_class["op"])),
        ("Binary", cmds(by_class["bin"])),
        ("Relations", cmds(by_class["rel"])),
        ("Ordinary", cmds(by_class["ord"])),
        ("Delimiters", cmds(by_class["open"] + by_class["close"]) + " `\\{` `\\}` `\\|`"),
        ("Alphabets", "`\\mathbb{A}`, `\\mathcal{A}`, `\\mathrm{word}`"),
        ("Operator names", cmds(list(p.NAMED_OPS)) + " `\\operatorname{word}`"),
        ("Accents", cmds(list(p.ACCENTS))),
        ("Spaces", "`\\,` `\\:` `\\>` `\\;` `\\!` `\\ ` `\\quad` `\\qquad`"),
    ]
    lines = ["| Group | Commands |", "| --- | --- |"]
    lines += [f"| {a} | {b} |" for a, b in rows]
    refused = ", ".join(f"`\\{n}`" for n in p.REFUSED)
    lines += ["", f"Refused: {refused}."]
    return "\n".join(lines)


def block_themes() -> str:
    """One row per theme: family, preferred layout, face and icon pack."""
    from okasa.themes import available_themes, load_theme

    lines = [
        "| Theme | Family | Layout | Face | Icons | Role hue |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for name in available_themes():
        t = load_theme(name)
        layout = t.prefers.layout or "any"
        hue = "yes" if t.role_hue else "no"
        lines.append(
            f"| `{name}` | {t.family} | `{layout}` | `{t.prefers.face}` | "
            f"`{t.prefers.icons}` | {hue} |"
        )
    return "\n".join(lines)


BLOCKS: dict[str, Callable[[], str]] = {
    "vocab": block_vocab,
    "commands": block_commands,
    "themes": block_themes,
}

_BLOCK = re.compile(
    r"(<!-- generated: (?P<name>[a-z]+) -->)(?P<body>.*?)(<!-- /generated -->)", re.DOTALL
)


def fill_blocks(check: bool) -> list[str]:
    """Fill every generated block of the pages. Return the pages that changed."""
    changed: list[str] = []
    for page in sorted(DOCS.glob("*.md")):
        text = page.read_text(encoding="utf-8")

        def fill(m: re.Match[str]) -> str:
            return m.group(1) + "\n" + BLOCKS[m.group("name")]() + "\n" + m.group(4)

        new = _BLOCK.sub(fill, text)
        if new != text:
            changed.append(page.name)
            if not check:
                page.write_text(new, encoding="utf-8")
    return changed


def page_example(page: str, name: str) -> str:
    """Return the fenced block that follows ``<!-- example: NAME -->`` in a page."""
    text = (DOCS / page).read_text(encoding="utf-8")
    match = re.search(rf"<!-- example: {re.escape(name)} -->\n```\w*\n(.*?)```", text, re.DOTALL)
    if match is None:
        raise SystemExit(f"docs/{page} has no example {name!r}")
    return match.group(1)


def write_figures(check: bool) -> list[str]:
    """Write every figure. Return the names of those that changed."""
    OUT.mkdir(parents=True, exist_ok=True)
    changed: list[str] = []
    demo = OUT / "notation-demo.svg"
    spec = OUT / "_notation-demo.yaml"
    spec.write_text(page_example("notation.md", "notation-demo"), encoding="utf-8")
    COMMANDS_LATE: dict[str, list[str]] = {
        demo.name: ["render", str(spec), "--theme", "math"],
    }
    for name, argv in COMMANDS_LATE.items():
        target = OUT / name
        before = target.read_text(encoding="utf-8") if target.exists() else None
        run(argv, target)
        after = target.read_text(encoding="utf-8")
        if before != after:
            changed.append(name)
            if check:
                if before is None:
                    target.unlink()
                else:
                    target.write_text(before, encoding="utf-8")
    spec.unlink()
    for name, argv in COMMANDS.items():
        target = OUT / name
        before = target.read_text(encoding="utf-8") if target.exists() else None
        run(argv, target)
        after = target.read_text(encoding="utf-8")
        if before != after:
            changed.append(name)
            if check:
                if before is None:
                    target.unlink()
                else:
                    target.write_text(before, encoding="utf-8")
    for legend in OUT.glob("*.legend.txt"):  # a journal preset writes one beside its figure
        legend.unlink()
    target = OUT / "notation-examples.svg"
    before = target.read_text(encoding="utf-8") if target.exists() else None
    svg = notation_sheet()
    if before != svg:
        changed.append(target.name)
        if not check:
            target.write_text(svg, encoding="utf-8")
    return changed


def main(argv: list[str] | None = None) -> int:
    """Run the script. Return 0, or 1 under ``--check`` when something is out of date."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="write nothing, exit 1 if stale")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT / "src"))
    import os

    os.chdir(ROOT)
    stale = write_figures(args.check) + fill_blocks(args.check)
    for name in stale:
        print(("stale: " if args.check else "wrote: ") + name)
    if not stale:
        print("up to date")
    return 1 if (args.check and stale) else 0


if __name__ == "__main__":
    raise SystemExit(main())
