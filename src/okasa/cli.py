"""Command line: render, inspect, gallery, schema, layouts, glyphs, plan, multiples, adapters.
The ``okasa`` command is public. This module is internal.

``okasa icons`` lists icon packs, checks a pack folder and draws contact sheets.
"""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TextIO

from rich.console import Console

from okasa._brand import banner, header, print_version, stdout_console
from okasa._version import __version__

__all__ = ["main"]


#: Choices that have a flag of their own. ``-O`` is for the options of a layout.
_FLAG_OPTIONS = ("width", "theme", "detail", "icons", "layout", "variant")


def _options(pairs: Sequence[str]) -> dict[str, Any]:
    """Parse ``key=value`` layout options. Values are read as JSON when possible."""
    out: dict[str, Any] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key:
            raise SystemExit(f"okasa: option {pair!r} is not of the form key=value")
        if key in _FLAG_OPTIONS:
            raise SystemExit(f"okasa: {key} has its own flag. Use --{key} {value}")
        try:
            out[key] = json.loads(value)
        except json.JSONDecodeError:
            out[key] = value
    return out


def _write(text: str | bytes, out: str | None) -> None:
    data = text if isinstance(text, bytes) else text.encode("utf-8")
    if out is None or out == "-":
        if isinstance(text, bytes):
            sys.stdout.buffer.write(data)
        else:
            sys.stdout.write(text)
        return
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    print(f"wrote {path} ({len(data):,} bytes)", file=sys.stderr)


#: Output formats of `okasa render`, with the file suffixes that select them.
FORMATS: dict[str, tuple[str, ...]] = {
    "svg": (".svg",),
    "html": (".html", ".htm"),
    "html-basic": (),
    "png": (".png",),
    "pdf": (".pdf",),
    "excalidraw": (".excalidraw",),
    "mermaid": (".mmd", ".mermaid"),
    "dot": (".dot", ".gv"),
}


def _format(args: argparse.Namespace) -> str:
    """The output format: the flag, else the suffix of the output file, else SVG."""
    if args.format:
        return str(args.format)
    if args.html_basic:
        return "html-basic"
    if args.html:
        return "html"
    suffix = Path(args.output).suffix.lower() if args.output else ""
    for name, suffixes in FORMATS.items():
        if suffix in suffixes:
            return name
    return "svg"


def _cmd_layouts(args: argparse.Namespace) -> int:
    from okasa.faces import FACES
    from okasa.layouts import available_layouts

    if args.matrix:
        return _print_matrix(as_json=args.json)
    layouts = available_layouts()
    if args.json:
        data = [
            {
                "name": name,
                "supports": sorted(cls.supports),
                "description": cls.describe(),
                "options": cls.option_defaults(),
                "faces": [face for face in FACES if face in cls.faces],
                "tracks": cls.tracks,
            }
            for name, cls in layouts.items()
        ]
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0
    width = max((len(name) for name in layouts), default=4)
    for name, cls in layouts.items():
        kinds = ", ".join(sorted(cls.supports))
        print(f"{name:<{width}}  {kinds:<8}  {cls.describe()}")
        if args.options:
            options = cls.option_defaults()
            listed = ", ".join(f"{key}={value!r}" for key, value in options.items())
            print(f"{'':<{width}}  {'':<8}  options: {listed}")
    return 0


#: What each support level means, for the legend of `okasa layouts --matrix`.
_LEVEL_WORDS = {
    "native": "the theme's preferred layout. A theme that prefers none: lanes and plates",
    "face": "the layout places the theme's face. The card face is the default drawing",
    "tokens": "the theme gives colour and type only",
}


def _print_matrix(*, as_json: bool) -> int:
    """Print the support level of every layout and theme pair."""
    from dataclasses import asdict

    from okasa.layouts import installed_layout, support_matrix
    from okasa.themes import available_themes, load_theme

    rows = support_matrix()
    if as_json:
        print(json.dumps([asdict(row) for row in rows], indent=2, ensure_ascii=False))
        return 0
    themes = available_themes()
    names = list(dict.fromkeys(row.layout for row in rows))
    level = {(row.layout, row.theme): row.level for row in rows}
    first = max([len("layout"), *(len(name) for name in names)])
    widths = [max(len(theme), 6) for theme in themes]

    def line(head: str, cells: list[str]) -> str:
        parts = [f"{head:<{first}}", *(f"{c:<{w}}" for c, w in zip(cells, widths, strict=True))]
        return "  ".join(parts).rstrip()

    print(line("layout", themes))
    for name in names:
        print(line(name, [level[name, theme] for theme in themes]))
    print()
    for word, meaning in _LEVEL_WORDS.items():
        print(f"{word:<6}  {meaning}")
    missing: dict[str, list[str]] = {}
    for theme in themes:
        preferred = load_theme(theme).prefers.layout
        if preferred is not None and installed_layout(preferred) is None:
            missing.setdefault(preferred, []).append(theme)
    for name, wanted in missing.items():
        print(f"Not installed: {name}, preferred by {', '.join(wanted)}. They use lanes or plates.")
    return 0


def _cmd_glyphs(args: argparse.Namespace) -> int:
    from okasa.glyphs import available_glyphs

    if args.excalidrawlib:
        from okasa.backends.excalidraw import dumps_excalidraw, glyph_library

        library = glyph_library(args.theme, style=args.style, icons=args.icons)
        _write(dumps_excalidraw(library), args.excalidrawlib)
        return 0
    if args.icons is not None:
        raise SystemExit(
            "okasa: --icons adds icons to a library. Give the file with --excalidrawlib"
        )
    glyphs = available_glyphs()
    width = max((len(name) for name in glyphs), default=4)
    for name, description in glyphs.items():
        print(f"{name:<{width}}  {description}")
    return 0


def _cmd_icons_list(args: argparse.Namespace) -> int:
    """List the packs, or the icons and aliases of one pack."""
    from okasa.icons import activate, available_packs, get_pack

    if args.pack is not None:
        pack = get_pack(activate(args.pack))
        if args.json:
            data: Any = {
                "pack": pack.id,
                "icons": [
                    {"id": i.id, "title": i.title, "tags": list(i.tags)}
                    for i in pack.icons.values()
                ],
                "aliases": dict(pack.aliases),
            }
            print(json.dumps(data, indent=2, ensure_ascii=False))
            return 0
        width = max((len(name) for name in pack.icons), default=4)
        for icon in pack.icons.values():
            tags = f"  [{', '.join(icon.tags)}]" if icon.tags else ""
            print(f"{icon.id:<{width}}  {icon.title}{tags}")
        if pack.aliases:
            pairs = ", ".join(f"{a} -> {t}" for a, t in pack.aliases.items())
            print(f"aliases: {pairs}")
        return 0
    packs = available_packs()
    if args.json:
        data = [
            {
                "id": p.id,
                "name": p.name,
                "version": p.version,
                "icons": len(p.icons),
                "aliases": len(p.aliases),
                "fallback": p.fallback,
                "source": p.source,
                "description": p.description,
                "license": p.license,
            }
            for p in packs.values()
        ]
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0
    width = max((len(name) for name in packs), default=4)
    for p in packs.values():
        print(f"{p.id:<{width}}  {len(p.icons):>4} icons  version {p.version}  {p.source}")
        print(f"{'':<{width}}  {p.name}. {p.description}".rstrip())
    return 0


def _cmd_icons_check(args: argparse.Namespace) -> int:
    """Check a pack folder. Exit 1 on an error."""
    from okasa.icons import check_pack

    report = check_pack(args.folder, strict=args.strict)
    for line in report.lines(verbose=args.verbose):
        print(line)
    return 0 if report.ok else 1


def _cmd_icons_sheet(args: argparse.Namespace) -> int:
    """Write the contact sheet of a pack as SVG."""
    from okasa.backends.svg import to_svg
    from okasa.icons import activate, contact_sheet, get_pack

    pack = get_pack(activate(args.pack))
    scene = contact_sheet(pack, columns=args.columns, theme=args.theme)
    _write(to_svg(scene), args.output)
    return 0


def _cmd_schema(args: argparse.Namespace) -> int:
    from okasa.spec import json_schema

    if args.kind == "view":
        from okasa.view import view_schema

        schema = view_schema()
    elif args.kind == "state":
        from okasa.view.payload import view_state_schema

        schema = view_state_schema()
    elif args.kind == "theme":
        from okasa.themes import theme_schema

        schema = theme_schema()
    elif args.kind == "plan":
        from okasa.provenance import plan_schema

        schema = plan_schema()
    elif args.kind == "needs":
        from okasa.provenance.needs import needs_schema

        schema = needs_schema()
    elif args.kind == "worked-example":
        from okasa.spec.worked import worked_schema

        schema = worked_schema()
    elif args.kind == "pack":
        from okasa.icons import pack_schema

        schema = pack_schema()
    elif args.kind in ("cil-manifest", "cil-dryrun"):
        from okasa.adapters.contracts import dump, load_contract

        contract = load_contract("cil_regionalization")
        version = contract.versions()[-1]
        if args.kind == "cil-manifest":
            _write(contract.manifest_text(version), args.output)
        else:
            _write(dump(contract.dryrun_schema(version)), args.output)
        return 0
    else:
        schema = json_schema(args.kind)
    _write(json.dumps(schema, indent=2, ensure_ascii=False) + "\n", args.output)
    return 0


def _render_source(path: str) -> Any:
    """A spec file, or the flow of the plan an output holds (``okasa render <output>``)."""
    import okasa as dt

    target = Path(path)
    spec_like = target.suffix.lower() in (".yaml", ".yml") or (
        target.suffix.lower() == ".json" and not target.name.endswith(".plan.json")
    )
    if spec_like:
        try:
            return dt.load(path)
        except Exception:
            if target.suffix.lower() != ".json":
                raise
    from okasa.provenance import find_plan, private_plan

    found = find_plan(target)
    if found is not None:
        found = private_plan(found, target.parent)
    if found is None:
        named = _document_adapter(path)
        if named is not None:
            from okasa.adapters import read
            from okasa.provenance import build_plan

            result = read(target, adapter=named)
            return result.flow.bind_plan(build_plan(result))
        if spec_like:
            return dt.load(path)
        raise SystemExit(
            f"okasa: {path} is neither a spec file nor an output that holds an okasa plan"
        )
    if found.spec is None:
        raise SystemExit(f"okasa: the plan in {path} carries no flow spec to draw")
    from okasa.spec.io import from_dict

    flow = dt.Flow.from_spec(from_dict(found.spec, origin=f"plan in {target.name}"))  # type: ignore[arg-type]
    return flow.bind_plan(found)


def _collapse(doc: Any, groups: str | None) -> Any:
    """The flow with the named function groups folded (``--collapse 2.0,3.0``)."""
    if not groups:
        return doc
    import okasa as dt
    from okasa.semantics.fold import fold_groups, parse_collapse

    if not isinstance(doc, dt.Flow):
        raise SystemExit("okasa: --collapse needs a flow spec, or a variant chosen with --variant")
    try:
        folded = fold_groups(doc.spec, parse_collapse(groups), plan=doc.plan)
    except ValueError as error:
        raise SystemExit(f"okasa: {error}") from None
    out = dt.Flow.from_spec(folded)
    kept = {n.id for n in folded.nodes}
    for node, bound in doc.bindings.items():
        if node in kept:
            out.bind(node, bound)
    if doc.runs is not None:
        out.bind_runs(doc.runs)
    return out.bind_plan(doc.plan)


def _cmd_render(args: argparse.Namespace) -> int:
    import okasa as dt
    from okasa.render import PresentationWarning

    args.theme = args.theme or ("print" if args.preset else "paper")
    doc = _render_source(args.spec)
    if args.variant:
        if not isinstance(doc, dt.VariantSet):
            raise SystemExit("okasa: --variant needs a variant set spec")
        doc = doc.flow(args.variant)
    for pair in args.bind:
        node, sep, path = pair.partition("=")
        if not sep:
            raise SystemExit(f"okasa: --bind {pair!r} is not of the form node=path")
        if not isinstance(doc, dt.Flow):
            raise SystemExit("okasa: --bind needs a flow spec, or a variant chosen with --variant")
        doc.bind(node, path)
    if args.runs:
        if not isinstance(doc, dt.Flow):
            raise SystemExit("okasa: --runs needs a flow spec, or a variant chosen with --variant")
        doc.bind_runs(args.runs)
    doc = _collapse(doc, args.collapse)
    options = _options(args.option)
    common: dict[str, Any] = {
        "detail": args.detail,
        "mode": args.mode,
        "theme": args.theme,
        "width": args.width,
    }
    if args.icons is not None:
        common["icons"] = args.icons
    kind = _format(args)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", PresentationWarning)
        warnings.simplefilter("always", UserWarning)
        text = _render(doc, args, kind, common, options)
    _presentation_notes(caught, doc, args, kind)
    _write(text, args.output)
    return 0


def _layout_note(category: type[Warning]) -> bool:
    """Whether a warning class belongs to a layout, such as ``NotationWarning`` or ``WrapWarning``.

    Read from the module of the class, so no layout is imported here.
    """
    module = getattr(category, "__module__", "") or ""
    return module == "okasa.layouts" or module.startswith("okasa.layouts.")


def _presentation_notes(
    caught: list[warnings.WarningMessage], doc: Any, args: argparse.Namespace, kind: str
) -> None:
    """Print the theme's fallbacks and the layout's notes once each, then the tokens-only note.

    A theme fallback prints as ``okasa: warning: <text>``. A layout warning prints
    as ``okasa: note: <text>``, without the file, line and source of Python's form.
    Other warnings keep Python's form, once per text.
    """
    from okasa.layouts import support
    from okasa.render import PresentationWarning, choose

    printed: set[tuple[type[Warning], str]] = set()
    for item in caught:
        text = str(item.message)
        if (item.category, text) in printed:
            continue
        printed.add((item.category, text))
        if issubclass(item.category, PresentationWarning):
            print(f"okasa: warning: {text}", file=sys.stderr)
        elif _layout_note(item.category):
            print(f"okasa: note: {text}", file=sys.stderr)
        else:
            warnings.showwarning(item.message, item.category, item.filename, item.lineno)
    if kind in ("mermaid", "dot"):
        return
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", PresentationWarning)
        choice = choose(doc.spec.kind, args.layout, theme=args.theme)
    level = support(choice.layout, choice.theme)
    if level.level == "tokens" and doc.spec.kind != "worked-example":
        print(
            f"okasa: note: layout {level.layout!r} with theme {level.theme!r}: {level.note}",
            file=sys.stderr,
        )


def _render(
    doc: Any, args: argparse.Namespace, kind: str, common: dict[str, Any], options: dict[str, Any]
) -> str | bytes:
    """Render a document in one output format."""
    text: str | bytes
    share = {"caption": getattr(args, "caption", None), "link": getattr(args, "link", None)}
    if getattr(args, "preset", None):
        return _render_preset(doc, args, kind, common, options)
    from okasa.provenance.doctext import is_document

    if kind == "png" and share["caption"] is None and is_document(getattr(doc, "plan", None)):
        share["caption"] = ""  # the footer says it all: a caption would repeat the title
    if kind != "png" and any(v is not None for v in share.values()):
        raise SystemExit("okasa: --caption and --link are for PNG. Write a .png file or use -f png")
    if kind == "html-basic":
        text = doc.to_html(None, args.layout, interactive=False, **common, **options)
    elif kind == "html":
        from okasa.view.html import ViewerNotBuilt

        watched = {"watch": True} if getattr(args, "watch", False) else {}
        try:
            text = doc.to_html(None, args.layout, **common, **options, **watched)
        except ViewerNotBuilt as error:
            raise ValueError(str(error)) from None
    elif kind in ("png", "pdf"):
        if args.output in (None, "-") and sys.stdout.isatty():
            raise SystemExit(f"okasa: --format {kind} writes bytes. Give a file with -o")
        try:
            if kind == "png":
                text = doc.to_png(None, args.layout, scale=args.scale, **share, **common, **options)
            else:
                text = doc.to_pdf(None, args.layout, **common, **options)
        except ImportError as error:
            raise SystemExit(f"okasa: {error}") from None
    elif kind == "excalidraw":
        text = doc.to_excalidraw(None, args.layout, style=args.style, **common, **options)
    elif kind in ("mermaid", "dot"):
        direction = str(options.get("direction", "LR"))
        text = (
            doc.to_mermaid(direction=direction)
            if kind == "mermaid"
            else doc.to_dot(direction=direction)
        )
    else:
        text = doc.to_svg(None, args.layout, **common, **options)
    return text


def _preset_names() -> list[str]:
    from okasa.presets import PRESETS

    return list(PRESETS)


def _render_preset(
    doc: Any, args: argparse.Namespace, kind: str, common: dict[str, Any], options: dict[str, Any]
) -> str | bytes:
    """Render a figure at a journal size: SVG in mm, vector PDF or PNG, and the legend file.

    A figure that does not fit writes nothing and exits 2.
    """
    from okasa.presets import PresetError, apply_preset, figure_svgs, get_preset, spec_notice
    from okasa.themes import load_theme

    if kind not in ("svg", "pdf", "png"):
        raise ValueError(f"--preset writes SVG, PDF or PNG, not {kind}")
    if args.output in (None, "-"):
        raise ValueError("--preset writes files. Give a file with -o")
    if common.get("width") is not None:
        raise ValueError("--preset sets the width. Use --width-mm to change it")
    if getattr(args, "caption", None) is not None or getattr(args, "link", None) is not None:
        raise ValueError("a preset has no PNG caption. The legend file is the caption")
    try:
        preset = get_preset(args.preset)
        theme = load_theme(common["theme"])
        build_args = {k: v for k, v in common.items() if k not in ("theme", "width")}

        def build(styled: Any, width: float) -> Any:
            return doc.scene(args.layout, theme=styled, width=width, **build_args, **options)

        spec_name = str(getattr(args, "spec", None) or getattr(args, "config", "") or "")
        title, subtitle, notice = spec_notice(doc.spec)
        figure = apply_preset(
            build,
            preset,
            theme,
            width_mm=args.width_mm,
            title=title,
            subtitle=subtitle,
            notice=notice,
            synthetic="synthetic" in spec_name.lower() or "synthetic" in doc.spec.id.lower(),
        )
    except PresetError as error:
        raise ValueError(str(error)) from None
    for note in figure.warnings:
        print(f"okasa: warning: {note}", file=sys.stderr)
    svg_mm, svg_pt = figure_svgs(figure)
    out = Path(args.output)
    legend = out.with_name(out.stem + ".legend.txt")
    _write(figure.legend, str(legend))
    if kind == "svg":
        return svg_mm
    if kind == "png":
        from okasa.backends.raster import svg_to_png

        return svg_to_png(svg_pt, scale=args.scale)
    from okasa.backends.raster import svg_to_pdf

    return svg_to_pdf(svg_pt, title=doc.spec.title)


def _export_document(args: argparse.Namespace) -> Any:
    """Load the spec of `okasa export` with its variant, bindings and run records."""
    import okasa as dt

    doc = dt.load(args.spec)
    if args.variant:
        if not isinstance(doc, dt.VariantSet):
            raise SystemExit("okasa: --variant needs a variant set spec")
        doc = doc.flow(args.variant)
    for pair in args.bind:
        node, sep, path = pair.partition("=")
        if not sep:
            raise SystemExit(f"okasa: --bind {pair!r} is not of the form node=path")
        if not isinstance(doc, dt.Flow):
            raise SystemExit("okasa: --bind needs a flow spec, or a variant chosen with --variant")
        doc.bind(node, path)
    if args.runs:
        if not isinstance(doc, dt.Flow):
            raise SystemExit("okasa: --runs needs a flow spec, or a variant chosen with --variant")
        doc.bind_runs(args.runs)
    return doc


def _publish(
    doc: Any, args: argparse.Namespace, common: dict[str, Any], options: dict[str, Any]
) -> None:
    """Write the publish folder and print each file, then one note per skipped file."""
    from okasa.flow import _PNG_SKIPPED
    from okasa.render import PresentationWarning

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", PresentationWarning)
        warnings.filterwarnings("always", message=_PNG_SKIPPED)
        written = doc.publish(
            args.publish,
            args.layout,
            caption=args.caption,
            link=args.link,
            scale=args.scale,
            **common,
            **options,
        )
    skipped = [w for w in caught if str(w.message).startswith(_PNG_SKIPPED)]
    _presentation_notes([w for w in caught if w not in skipped], doc, args, "html")
    for path in written:
        print(f"wrote {path} ({path.stat().st_size:,} bytes)", file=sys.stderr)
    for item in skipped[:1]:
        print(f"okasa: note: {item.message}", file=sys.stderr)


def _cmd_export(args: argparse.Namespace) -> int:
    """Write a publish folder for a static host."""
    doc = _export_document(args)
    common: dict[str, Any] = {
        "detail": args.detail,
        "mode": args.mode,
        "theme": args.theme,
        "width": args.width,
    }
    if args.icons is not None:
        common["icons"] = args.icons
    _publish(doc, args, common, _options(args.option))
    return 0


def _cmd_inspect(args: argparse.Namespace) -> int:
    from okasa.data import open as open_data

    ref = open_data(args.path, **({"format": args.format} if args.format else {}))
    info = ref.describe()
    if args.json:
        print(json.dumps(info, indent=2, ensure_ascii=False, default=str))
    else:
        summary = ref.summary()
        print(f"{summary.format}  {summary.name}")
        lazy = "metadata and labels only, array values not loaded"
        print(f"  read:   {lazy if summary.lazy else 'rows scanned'}")
        if summary.sizes:
            dims = ", ".join(f"{name} {size:,}" for name, size in summary.sizes.items())
            print(f"  dims:   {dims}")
        if summary.chunks:
            chunks = ", ".join(f"{name} {size:,}" for name, size in summary.chunks.items())
            print(f"  chunks: {chunks}")
        if summary.variables:
            print(f"  vars:   {', '.join(summary.variables)}")
        if summary.dtype:
            print(f"  dtype:  {summary.dtype}")
        coo = summary.extra.get("coo") if summary.extra else None
        if coo:
            print(
                f"  sparse: W[{coo['source']}, {coo['target']}]  nnz {coo['nnz']:,}  "
                f"normalization {coo.get('normalization')}  "
                f"sums ok {coo.get('sums_ok')}/{coo.get('checked')}"
            )
    if args.svg:
        _write(ref.to_svg(theme=args.theme, width=args.width), args.svg)
    if args.html:
        from okasa.notebook import svg_to_html

        svg = ref.to_svg(theme=args.theme, width=args.width)
        page = (
            '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            f"<title>Data card: {ref.name}</title>\n</head>\n<body>\n{svg_to_html(svg)}\n"
            "</body>\n</html>\n"
        )
        _write(page, args.html)
    return 0


def _cmd_gallery(args: argparse.Namespace) -> int:
    """Build the gallery, or with ``--all`` every tutorial file with every layout."""
    from okasa.gallery import build_all, build_gallery

    source = Path(args.source)
    if args.all:
        if args.out is None:
            raise ValueError("gallery --all writes every combination. Name a folder with --out")
        docs = (Path.cwd() / "docs").resolve()
        target = Path(args.out).resolve()
        if target == docs or docs in target.parents:
            raise ValueError(
                "gallery --all never writes into docs/. Name a folder outside it with --out"
            )
        report = build_all(source, target, only=args.only or None, theme=args.theme or "paper")
    else:
        extra = [flag for flag, value in (("--only", args.only), ("--theme", args.theme)) if value]
        if extra:
            raise ValueError(
                f"gallery: {', '.join(extra)} works with --all only. "
                "The gallery renders the list in okasa.gallery.FIGURES"
            )
        report = build_gallery(source, Path(args.out or "docs/gallery"))
    for line in report.lines:
        print(line)
    for note in report.notes:
        print(f"okasa: note: {note}", file=sys.stderr)
    for failure in report.failures:
        print(f"okasa: failed: {failure}", file=sys.stderr)
    print(
        f"{report.count} figures, {report.total_bytes:,} bytes, in {report.seconds:.1f} s. "
        f"Index: {report.index}",
        file=sys.stderr,
    )
    return 1 if report.failures else 0


#: Views of `okasa plan`, with the output format of `okasa render` that each one uses.
PLAN_VIEWS: dict[str, str | None] = {
    "canvas": "html",
    "svg": "svg",
    "png": "png",
    "pdf": "pdf",
    "spec": None,
    "checks": None,
    "plan": None,
    "prov": None,
    "rocrate": None,
}


def _binds(pairs: Sequence[str]) -> dict[str, str]:
    """``node=path`` pairs as a mapping."""
    out: dict[str, str] = {}
    for pair in pairs:
        node, sep, path = pair.partition("=")
        if not sep or not node:
            raise SystemExit(f"okasa: --bind {pair!r} is not of the form node=path")
        out[node] = path
    return out


def _plan_of_target(args: argparse.Namespace) -> Any:
    """The plan of a config file (``--adapter`` or the sections name it) or of a stamped output."""
    from okasa.provenance import find_plan, plan, private_plan
    from okasa.provenance.model import RESTAMP

    adapter = args.adapter
    if adapter is None:
        from okasa.provenance.build import is_flow_spec, spec_plan

        if is_flow_spec(args.target):
            if args.inspect or args.bind or args.call:
                raise SystemExit("okasa: --inspect, --bind and --call need a config file")
            return spec_plan(args.target)
    if adapter is None and Path(args.target).suffix.lower() in (".toml", ".yaml", ".yml"):
        from okasa.adapters import AdapterError, detect_adapter

        try:
            adapter = detect_adapter(args.target)
        except AdapterError as error:
            raise SystemExit(f"okasa: {error}") from None
    if adapter is not None and _reads_documents(adapter, args.target):
        document = _plan_of_document(args, adapter)
    elif adapter is not None:
        document = plan(
            args.target,
            adapter=adapter,
            inspect=args.inspect,
            call=args.call,
            bind=_binds(args.bind),
        )
    else:
        found = find_plan(args.target)
        named = _document_adapter(args.target) if found is None else None
        if named is not None:
            return _plan_of_document(args, named)
        if args.inspect or args.bind or args.call:
            raise SystemExit("okasa: --inspect, --bind and --call need a config file")
        if found is None:
            raise SystemExit(
                f"okasa: {args.target} holds no okasa plan. {RESTAMP} For a config file, the "
                f"adapter is read from its sections, or named with --adapter (see `okasa adapters`)"
            )
        document = private_plan(found, Path(args.target).parent)
    return document


def _document_adapter(target: str) -> str | None:
    """The adapter that claims a JSON document that holds no plan, or None."""
    from okasa.adapters import detect_document

    return detect_document(target)


def _reads_documents(adapter: str, target: str) -> bool:
    """True when the adapter has a reader for documents and the target is a file of that kind."""
    from okasa.adapters import get_adapter

    cls = get_adapter(adapter)
    return cls.documents is not None and Path(target).suffix.lower() in cls.document_suffixes


_DOCUMENT_ONLY = (
    "a document holds its own measurements. --inspect, --call and --bind read files for a config"
)


def _plan_of_document(args: argparse.Namespace, adapter: str) -> Any:
    """The plan of a document of the library: a manifest (as-run) or a dry run (planned)."""
    from okasa.provenance import plan

    if args.inspect or args.bind or args.call:
        raise ValueError(_DOCUMENT_ONLY)
    return plan(args.target, adapter=adapter)


def _cmd_show(args: argparse.Namespace) -> int:
    """Print the text view of a plan: from a config with ``--adapter``, or from an output."""
    document = _plan_of_target(args)
    if args.json:
        _write(document.to_json(), args.output)
        return 0
    level = "brief" if args.brief else "math" if args.math else "default"
    width: int | None = args.width
    if width is None and not args.wide and args.output in (None, "-") and sys.stdout.isatty():
        import shutil

        width = shutil.get_terminal_size().columns
    _write(document.text(level, None if args.wide else width), args.output)
    return 0


def _cmd_methods(args: argparse.Namespace) -> int:
    """Print one paragraph for the methods section of a paper, built from the plan only."""
    from okasa.provenance import methods_paragraph

    _write(methods_paragraph(_plan_of_target(args), verbose=args.verbose) + "\n", args.output)
    return 0


def _fail(message: str) -> int:
    """Print an error of ``okasa diff`` and return 2. Exit 1 means that the runs differ."""
    print(f"okasa: {message}", file=sys.stderr)
    return 2


def _cmd_diff(args: argparse.Namespace) -> int:
    """Compare two runs: stamped outputs, plan.json files, or configs with --adapter.

    Exit 0 when nothing differs, 1 when something does, 2 on a usage or read error.
    """
    from okasa.provenance.diff import diff_figure, diff_plans, read_side

    sides = []
    for target, call in ((args.a, args.call_a), (args.b, args.call_b)):
        try:
            sides.append(
                read_side(
                    target,
                    adapter=args.adapter,
                    inspect=args.inspect,
                    call=call,
                    private=True,
                )
            )
        except ValueError as error:
            return _fail(str(error))
    a, b = sides
    for name, side in ((args.a, a), (args.b, b)):
        # A document the reader refused holds no steps: a diff of it would call every step gone.
        unread = [g for g in side.gaps if g.kind in ("unknown-version", "invalid-document")]
        if unread:
            return _fail(f"{Path(name).name} was not read. {unread[0].text}")
    diff = diff_plans(a, b, labels=(Path(args.a).name, Path(args.b).name))
    if args.json:
        _write(diff.model_dump_json(indent=2) + "\n", args.output)
    elif args.figure and (args.output or "").lower().endswith(".html"):
        import okasa as dt
        from okasa.spec.io import from_dict

        if b.spec is None:
            return _fail("plan B carries no flow spec to draw")
        if _options(args.option).get("track"):
            return _fail("a diff figure shows no track: both dim everything else")
        try:
            spec = from_dict(b.spec, origin=args.b)
        except Exception as error:  # a plan written by another okasa
            return _fail(f"the flow of plan B does not load: {error}")
        flow = dt.Flow.from_spec(spec).bind_plan(b)  # type: ignore[arg-type]
        _write(flow.to_html(None, args.layout, theme=args.theme, diff=diff), args.output)
    elif args.figure:
        options = _options(args.option)
        try:
            scene = diff_figure(
                diff,
                b,
                layout=args.layout,
                theme=args.theme,
                detail=args.detail,
                width=args.width,
                **options,
            )
        except ValueError as error:
            return _fail(str(error))
        from okasa.backends.svg import to_svg

        svg = to_svg(scene)
        out = args.output or ""
        if out.lower().endswith(".png"):
            from okasa.backends.raster import svg_to_png

            _write(svg_to_png(svg, scale=args.scale), out)
        else:
            _write(svg, args.output)
    else:
        _write(diff.text(), args.output)
    return 0 if diff.same else 1


def _needs_args(args: argparse.Namespace) -> tuple[list[Path], int | None]:
    """The ``--root`` folders and the hash limit of ``needs``, ``who-needs`` and ``orphans``."""
    from okasa.provenance.needs import parse_size

    roots = [Path(r) for r in args.root]
    for root in roots:
        if not root.is_dir():
            raise FileNotFoundError(f"--root {root.name} is not a folder")
    return roots, parse_size(args.hash_limit)


def _needs_emit(args: argparse.Namespace, report: Any) -> int:
    """Print a report as text or JSON, with no absolute path, and return its exit code."""
    from okasa.provenance.files import scrub
    from okasa.provenance.needs_text import render

    if args.json:
        text = json.dumps(scrub(report.model_dump(mode="json")), indent=2, ensure_ascii=False)
        text += "\n"
    else:
        text = str(scrub(render(report)))
    if args.output in (None, "-"):
        sys.stdout.write(text)
    else:
        target = Path(args.output)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        print(f"wrote {target.name} ({len(text.encode()):,} bytes)", file=sys.stderr)
    return int(report.exit_code)


def _cmd_needs(args: argparse.Namespace) -> int:
    """List the files a run needs: sources and derived files, with hashes and status."""
    from okasa.provenance.needs import find_plans, load_target, needs

    roots, limit = _needs_args(args)
    try:
        plan = _plan_of_target(args)
    except SystemExit as error:  # the reader of `okasa show` exits with a message: exit 2 here
        if isinstance(error.code, str):
            raise ValueError(error.code.removeprefix("okasa: ")) from None
        raise
    found = find_plans(args.plans) if args.plans else None
    if args.depth < 0:
        raise ValueError("--depth must be 0 or more")
    report = needs(
        load_target(args.target, plan),
        plans=found,
        depth=args.depth,
        roots=roots,
        hash_limit=limit,
        hash_files=not args.no_hash,
    )
    return _needs_emit(args, report)


def _cmd_who_needs(args: argparse.Namespace) -> int:
    """List the plans that reference one file."""
    from okasa.provenance.needs import find_plans, who_needs

    roots, limit = _needs_args(args)
    report = who_needs(
        Path(args.file),
        find_plans(args.plans),
        roots=roots,
        hash_limit=limit,
        hash_files=not args.no_hash,
    )
    return _needs_emit(args, report)


def _cmd_orphans(args: argparse.Namespace) -> int:
    """List the files under a folder that no known plan references. Nothing is deleted."""
    from okasa.provenance.needs import find_plans, orphans

    roots, limit = _needs_args(args)
    report = orphans(
        Path(args.folder),
        find_plans(args.plans),
        recurse=not args.no_recurse,
        roots=roots,
        hash_limit=limit,
        hash_files=not args.no_hash,
    )
    return _needs_emit(args, report)


def _pairs(items: Sequence[str]) -> dict[str, Any]:
    """Parse ``key=value`` pairs of ``okasa annotate``. A JSON value is kept as JSON."""
    out: dict[str, Any] = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep or not key:
            raise ValueError(f"{item!r} is not of the form key=value")
        try:
            out[key] = json.loads(value)
        except json.JSONDecodeError:
            out[key] = value
    return out


def _slurm_values(args: argparse.Namespace, current: dict[str, Any]) -> dict[str, Any]:
    """The ``slurm.*`` values that ``--slurm`` writes: the old record goes, the new one comes."""
    import time

    from okasa.provenance import slurm

    if args.slurm_file and not args.slurm:
        raise ValueError("--slurm-file needs --slurm JOBID or --slurm auto")
    if args.slurm_include and not args.slurm:
        raise ValueError("--slurm-include needs --slurm")
    retry = bool(args.retry or args.retry_of)
    if retry and (not args.slurm or args.slurm == "auto"):
        raise ValueError("--retry needs --slurm JOBID, the job that ran the tasks again")
    if not args.slurm:
        return {}
    job = slurm.selector_from_record(current) if args.slurm == "auto" else args.slurm
    include = list(args.slurm_include)
    if args.slurm_file:
        text = Path(args.slurm_file).read_text(encoding="utf-8")
    else:
        text = slurm.run_sacct(job, fields=include)
    tries = 0
    while True:
        record = slurm.record_from_rows(slurm.parse_sacct(text), job, include=include)
        if args.slurm_file or slurm.is_final(record) or tries >= args.slurm_retries:
            break
        tries += 1
        time.sleep(args.slurm_wait)
        text = slurm.run_sacct(job, fields=include)
    record["slurm.read_at"] = slurm.read_time()
    record["slurm.source"] = "sacct-file" if args.slurm_file else "sacct"
    if args.slurm_file and slurm.is_synthetic(text):
        record["slurm.synthetic"] = True
    # A retry keeps the record of its step. Any other record replaces the old one.
    values: dict[str, Any] = {} if retry else {k: None for k in current if k.startswith("slurm.")}
    values.update(record)
    return values


def _cmd_annotate(args: argparse.Namespace) -> int:
    """Add notes and Slurm records to the plan of an output, and write it back."""
    from okasa.provenance import find_plan, stamp
    from okasa.provenance.annotate import resolve_step
    from okasa.provenance.model import RESTAMP

    document = find_plan(args.target)
    if document is None:
        raise ValueError(
            f"{args.target} holds no okasa plan. Stamp it first, or pass a plan.json. {RESTAMP}"
        )
    step = resolve_step(document, args.step) if args.step else None
    current = document.annotations.steps.get(step, {}) if step else document.annotations.run
    retry = bool(args.retry or args.retry_of)
    if retry and (args.set or args.unset):
        raise ValueError("--retry adds a Slurm record. Do not give --set or --unset with it")
    values = _slurm_values(args, dict(current))
    values.update(_pairs(args.set))
    values.update(dict.fromkeys(args.unset))
    if not values:
        raise ValueError("nothing to do. Give --set, --unset or --slurm")
    before = dict(current)
    document.annotate(step, values, retry=retry, retry_of=args.retry_of)
    after = document.annotations.steps.get(step, {}) if step else document.annotations.run
    target = Path(args.target)
    if target.suffix.lower() == ".json":
        target.write_text(document.to_json(), encoding="utf-8")
    else:
        stamp(target, document, slurm=False)
    changed = sum(1 for k in after if before.get(k) != after[k])
    removed = sum(1 for k in before if k not in after)
    where = f"step {step}" if step else "the run"
    if retry:
        print(f"annotated {where} of {target.name}: retry {values['slurm.job_id']} added")
        return 0
    print(f"annotated {where} of {target.name}: {changed} set, {removed} removed")
    return 0


def _cmd_plan(args: argparse.Namespace) -> int:
    """Read a config with an adapter and write one view of the plan.

    Exit 0 when no check fails, 1 when a check fails (the output is still
    written), 2 on a usage or read error.
    """
    from okasa.adapters import read
    from okasa.provenance.files import use_sites

    args.theme = args.theme or ("print" if args.preset else "paper")
    result = read(args.config, adapter=args.adapter, inspect=args.inspect, call=args.call)
    with use_sites(result.sites):
        return _plan_views(args, result)


def _plan_views(args: argparse.Namespace, result: Any) -> int:
    """Write the view of ``okasa plan``, with the site file of the config in force."""
    from okasa.render import PresentationWarning

    doc = result.flow
    kind = PLAN_VIEWS[args.view]
    if kind is not None or args.publish:
        from okasa.provenance import build_plan

        # Figures read the plan of the run: numbers, groups, levels and sizes.
        doc.bind_plan(build_plan(result, inspect=args.inspect))
        doc = _collapse(doc, args.collapse)
    text: str | bytes | None = None
    if args.view in ("plan", "prov", "rocrate") or args.bind:
        from okasa.provenance import build_plan

        if args.bind and args.view not in ("plan", "prov", "rocrate"):
            raise SystemExit("okasa: --bind applies to --view plan, prov and rocrate")
        document = build_plan(result, inspect=args.inspect, bind=_binds(args.bind))
    if args.view == "prov":
        from okasa.provenance.prov import prov_records

        if args.output is None:
            raise SystemExit(
                "okasa: --view prov writes one record per output file. Name a folder with -o"
            )
        for path in prov_records(document, args.output):
            print(f"wrote {path}", file=sys.stderr)
    elif args.view == "rocrate":
        from okasa.provenance.rocrate import write_rocrate

        if args.output is None:
            raise SystemExit(
                "okasa: --view rocrate writes ro-crate-metadata.json. Name a folder with -o"
            )
        print(f"wrote {write_rocrate(document, args.output)}", file=sys.stderr)
    elif args.view == "plan":
        text = document.to_json()
    elif args.publish:
        if args.output is not None:
            raise SystemExit("okasa: --publish writes a folder. Leave out -o")
        shared: dict[str, Any] = {"detail": args.detail, "theme": args.theme, "width": args.width}
        if args.icons is not None:
            shared["icons"] = args.icons
        _publish(doc, args, shared, _options(args.option))
    elif args.view == "checks":
        text = result.checks_json() if args.json else result.report()
    elif args.view == "spec":
        text = doc.to_yaml()
    else:
        assert kind is not None
        common: dict[str, Any] = {"detail": args.detail, "theme": args.theme, "width": args.width}
        if args.icons is not None:
            common["icons"] = args.icons
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", PresentationWarning)
            warnings.simplefilter("always", UserWarning)
            text = _render(doc, args, kind, common, _options(args.option))
        _presentation_notes(caught, doc, args, kind)
    if text is not None:
        _write(text, args.output)
    counts = ", ".join(f"{n} {status}" for status, n in result.counts().items())
    print(f"okasa: plan: {len(result.checks)} checks: {counts}", file=sys.stderr)
    if result.failed:
        print("okasa: plan: a check failed. See --view checks", file=sys.stderr)
        return 1
    return 0


def _cmd_multiples(args: argparse.Namespace) -> int:
    """Draw the same flow for several configs or plans, in one grid.

    Exit 0 on success, 2 on a usage or read error, or a figure that does not fit a preset.
    """
    from okasa.backends.svg import to_svg
    from okasa.multiples import (
        build_panels,
        differing_keys,
        draw_multiples,
        footer_lines,
        panel_lines,
        synthetic_inputs,
    )
    from okasa.presets import MM_PT, PresetError, apply_preset, figure_svgs, get_preset
    from okasa.scene.parts import PRESET_HOOK
    from okasa.themes import load_theme

    names = [n.strip() for n in args.names.split(",")] if args.names else None
    panels = build_panels(
        args.inputs, adapter=args.adapter, names=names, inspect=args.inspect, private=True
    )
    out = args.output
    if out in (None, "-"):
        raise ValueError("multiples writes a file. Give one with -o out.svg, .pdf or .png")
    suffix = Path(out).suffix.lower()
    if suffix not in (".svg", ".pdf", ".png"):
        raise ValueError("multiples writes .svg, .pdf or .png")
    synthetic = synthetic_inputs(args.inputs)
    theme = load_theme(args.theme or ("print" if args.preset else "paper"))
    if not args.preset:
        if args.width_mm is not None:
            raise ValueError("--width-mm needs --preset")
        scene = draw_multiples(
            panels, theme, sizes=args.sizes, width=args.width, synthetic=synthetic
        )
        svg = to_svg(scene)
        if suffix == ".svg":
            _write(svg, out)
        elif suffix == ".png":
            from okasa.backends.raster import svg_to_png

            _write(svg_to_png(svg, scale=args.scale), out)
        else:
            from okasa.backends.raster import svg_to_pdf

            _write(svg_to_pdf(svg, title=scene.title), out)
        return 0
    if args.width is not None:
        raise ValueError("--preset sets the width. Use --width-mm to change it")
    try:
        preset = get_preset(args.preset)
        keys = differing_keys(panels)

        def build(styled: Any, width: float) -> Any:
            hook = PRESET_HOOK.get()
            if hook is not None:
                hook.title = "Small multiples of " + ", ".join(p.name for p in panels)
                hook.panels = panel_lines(panels, keys)
                hook.notice = footer_lines(panels, keys, args.sizes, synthetic)
            k = preset.body / 12.0
            return draw_multiples(
                panels,
                styled,
                sizes=args.sizes,
                width=width,
                margin=MM_PT / k,
                gap=3 * MM_PT / k,
                lettered=True,
                synthetic=synthetic,
            )

        figure = apply_preset(build, preset, theme, width_mm=args.width_mm, synthetic=synthetic)
    except PresetError as error:
        raise ValueError(str(error)) from None
    for note in figure.warnings:
        print(f"okasa: warning: {note}", file=sys.stderr)
    svg_mm, svg_pt = figure_svgs(figure)
    _write(figure.legend, str(Path(out).with_name(Path(out).stem + ".legend.txt")))
    if suffix == ".svg":
        _write(svg_mm, out)
    elif suffix == ".png":
        from okasa.backends.raster import svg_to_png

        _write(svg_to_png(svg_pt, scale=args.scale), out)
    else:
        from okasa.backends.raster import svg_to_pdf

        _write(svg_to_pdf(svg_pt, title=figure.scene.title), out)
    return 0


def _cmd_adapters(args: argparse.Namespace) -> int:
    """List the adapters with the upstream schema each follows."""
    from okasa.adapters import available_adapters

    adapters = available_adapters()
    if args.json:
        data = [
            {
                "name": name,
                "follows": cls.follows,
                "suffixes": list(cls.suffixes),
                "calls": cls.calls,
                "description": cls.describe(),
            }
            for name, cls in adapters.items()
        ]
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0
    name_w = max((len(n) for n in adapters), default=4)
    follow_w = max((len(c.follows) for c in adapters.values()), default=7)
    suffix_w = max((len(", ".join(c.suffixes)) for c in adapters.values()), default=8)
    for name, cls in adapters.items():
        suffixes = ", ".join(cls.suffixes)
        print(
            f"{name:<{name_w}}  {cls.follows:<{follow_w}}  {suffixes:<{suffix_w}}  {cls.describe()}"
        )
    return 0


def _sites_option(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--sites",
        metavar="FILE",
        default=None,
        help="site file that declares the roots a path may show. Without it: "
        "$OKASA_SITES, then the nearest okasa.sites.toml, then ~/.config/okasa/sites.toml. "
        "Any other absolute path keeps only its last component",
    )


def _needs_options(p: argparse.ArgumentParser, *, plans_required: bool) -> None:
    """The options the three file commands share."""
    p.add_argument(
        "--plans",
        action="append",
        default=[],
        required=plans_required,
        metavar="PATH",
        help="a plan or a folder of plans, searched recursively. Repeatable",
    )
    p.add_argument(
        "--root",
        action="append",
        default=[],
        metavar="DIR",
        help="the folder that relative paths start from. Replaces the root of a document. "
        "Repeatable",
    )
    p.add_argument(
        "--hash-limit",
        default="1GiB",
        metavar="SIZE",
        help="hash files up to this size: 1GiB, 500MB, 0 or none. Default: 1GiB",
    )
    p.add_argument("--no-hash", action="store_true", help="compare no hash")
    p.add_argument("--json", action="store_true", help="print the answer as JSON (okasa.needs)")
    p.add_argument("--output", "-o", default=None, help="output file. Default: standard output")
    _sites_option(p)


def _share_options(p: argparse.ArgumentParser) -> None:
    """Add ``--caption`` and ``--link``: the lines under a PNG for Docs and Slides."""
    p.add_argument(
        "--caption",
        default=None,
        metavar="TEXT",
        help='PNG: text under the figure. Default: the title, then "Schematic." for a schematic '
        'spec. "" draws none',
    )
    p.add_argument(
        "--link",
        default=None,
        metavar="URL",
        help="PNG: adds the line 'Interactive view: URL' under the figure",
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="okasa",
        description="Draw scientific computation as clear, reusable figures.",
    )
    parser.add_argument("--version", action="store_true", help="show the version and exit")
    sub = parser.add_subparsers(dest="command", metavar="command")

    p = sub.add_parser(
        "render",
        help="render a spec file to SVG, interactive HTML, PNG, PDF, Excalidraw, Mermaid or DOT",
    )
    p.add_argument(
        "spec",
        help="spec file (.yaml or .json), or an output that holds an okasa plan (see `okasa show`)",
    )
    p.add_argument("--layout", "-l", default=None, help="layout name (see `okasa layouts`)")
    p.add_argument("--detail", choices=["full", "minimal"], default="full")
    p.add_argument("--mode", choices=["concept", "inspect"], default=None)
    p.add_argument(
        "--theme",
        default=None,
        help="theme name or a theme file. Default: paper, and print with --preset "
        "(see `okasa layouts --matrix`)",
    )
    p.add_argument(
        "--icons",
        default=None,
        metavar="PACK",
        help="icon pack id or folder. Without it, icons are drawn only if the theme names a pack",
    )
    p.add_argument("--width", type=float, default=None, help="target width in pixels, e.g. 700")
    p.add_argument(
        "--preset",
        default=None,
        metavar="NAME",
        help="lay the figure out at a journal size, with its type and line weights ("
        + ", ".join(_preset_names())
        + "). Writes SVG (size in mm), PDF or PNG and a .legend.txt beside it. "
        "Default theme: print",
    )
    p.add_argument(
        "--width-mm",
        type=float,
        default=None,
        metavar="MM",
        help="with --preset: the width in mm. Required for the presets whose size is not verified",
    )
    p.add_argument("--variant", default=None, help="render one variant of a variant set as a flow")
    p.add_argument(
        "--bind", action="append", default=[], metavar="NODE=PATH", help="bind a node to a file"
    )
    p.add_argument(
        "--runs", default=None, metavar="FILE", help="attach run records (a run set file)"
    )
    p.add_argument(
        "--collapse",
        default=None,
        metavar="GROUPS",
        help="fold function groups into one node each, for example 2.0,3.0",
    )
    p.add_argument(
        "--option", "-O", action="append", default=[], metavar="KEY=VALUE", help="layout option"
    )
    p.add_argument(
        "--html",
        action="store_true",
        help="write the interactive viewer as one HTML file (also for -o FILE.html)",
    )
    p.add_argument(
        "--html-basic",
        action="store_true",
        help="write the basic HTML viewer: a static SVG with pan, zoom and node details",
    )
    p.add_argument(
        "--format",
        "-f",
        choices=list(FORMATS),
        default=None,
        help="output format. Default: from the suffix of the output file, else svg",
    )
    p.add_argument(
        "--scale", type=float, default=2.0, help="PNG only: image pixels per figure pixel"
    )
    p.add_argument(
        "--style",
        choices=["clean", "hand"],
        default="clean",
        help="Excalidraw only: straight strokes or the hand-drawn look",
    )
    _share_options(p)
    p.add_argument("--output", "-o", default=None, help="output file. Default: standard output")
    p.add_argument(
        "--watch",
        action="store_true",
        help="redraw when the watched files change, with one status line. Ctrl-C stops",
    )
    _sites_option(p)
    p.set_defaults(run=_cmd_render)

    p = sub.add_parser(
        "export",
        help="write a publish folder for GitHub Pages or any static host: index.html, "
        "figure.svg, figure.png, view.json",
    )
    p.add_argument("spec", help="spec file (.yaml or .json)")
    p.add_argument(
        "--publish",
        required=True,
        metavar="DIR",
        help="folder to write. Files of the publish folder are replaced, other files stay",
    )
    p.add_argument("--layout", "-l", default=None, help="layout of the static figure")
    p.add_argument("--detail", choices=["full", "minimal"], default="full")
    p.add_argument("--mode", choices=["concept", "inspect"], default=None)
    p.add_argument("--theme", default="paper", help="theme name or a theme file. Default: paper")
    p.add_argument("--icons", default=None, metavar="PACK", help="icon pack id or folder")
    p.add_argument("--width", type=float, default=None, help="target width in pixels, e.g. 700")
    p.add_argument("--variant", default=None, help="export one variant of a variant set as a flow")
    p.add_argument(
        "--bind", action="append", default=[], metavar="NODE=PATH", help="bind a node to a file"
    )
    p.add_argument(
        "--runs", default=None, metavar="FILE", help="attach run records (a run set file)"
    )
    p.add_argument(
        "--option", "-O", action="append", default=[], metavar="KEY=VALUE", help="layout option"
    )
    p.add_argument(
        "--scale", type=float, default=2.0, help="figure.png: image pixels per figure pixel"
    )
    _share_options(p)
    p.set_defaults(run=_cmd_export)

    p = sub.add_parser("inspect", help="show the metadata of a data file without loading it")
    p.add_argument("path", help="Zarr store, NetCDF, CSV or Parquet file")
    p.add_argument("--format", default=None, help="override the format: zarr, netcdf, csv, parquet")
    p.add_argument("--json", action="store_true", help="print all metadata as JSON")
    p.add_argument("--svg", default=None, metavar="FILE", help="write the data card as SVG")
    p.add_argument("--html", default=None, metavar="FILE", help="write the data card as HTML")
    p.add_argument("--theme", default="light")
    p.add_argument("--width", type=float, default=420.0)
    p.set_defaults(run=_cmd_inspect)

    p = sub.add_parser("gallery", help="build the gallery of the docs from the tutorial files")
    p.add_argument("--source", default="docs/tutorial", help="the tutorial folder")
    p.add_argument("--out", default=None, help="output folder. Default: docs/gallery")
    p.add_argument(
        "--all",
        action="store_true",
        help="render every tutorial file with every layout. Needs --out outside docs/",
    )
    p.add_argument(
        "--only", action="append", default=[], metavar="FILE", help="with --all: limit to one file"
    )
    p.add_argument("--theme", default=None, help="with --all: theme of every figure. Default paper")
    p.set_defaults(run=_cmd_gallery)

    p = sub.add_parser(
        "schema", help="print the JSON Schema of the spec, the view payload or a theme file"
    )
    p.add_argument(
        "--kind",
        choices=[
            "flow",
            "variants",
            "all",
            "view",
            "state",
            "theme",
            "pack",
            "plan",
            "cil-manifest",
            "cil-dryrun",
            "needs",
            "worked-example",
        ],
        default="all",
    )
    p.add_argument("--output", "-o", default=None)
    p.set_defaults(run=_cmd_schema)

    p = sub.add_parser("layouts", help="list the registered layouts")
    p.add_argument("--options", action="store_true", help="also list the options of each layout")
    p.add_argument(
        "--matrix", action="store_true", help="print how well each layout draws each theme"
    )
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=_cmd_layouts)

    p = sub.add_parser("glyphs", help="list the registered glyphs, or write them as a library")
    p.add_argument(
        "--excalidrawlib",
        default=None,
        metavar="FILE",
        help="write every glyph and node shape as an Excalidraw library (.excalidrawlib)",
    )
    p.add_argument("--theme", default="light")
    p.add_argument("--style", choices=["clean", "hand"], default="clean")
    p.add_argument(
        "--icons",
        default=None,
        metavar="PACK",
        help="with --excalidrawlib: also add every icon of this pack (an id or a pack folder)",
    )
    p.set_defaults(run=_cmd_glyphs)

    p = sub.add_parser("icons", help="list icon packs, check a pack folder, draw a contact sheet")
    icons = p.add_subparsers(dest="icons_command", metavar="action", required=True)
    q = icons.add_parser("list", help="list the packs, or the icons of one pack")
    q.add_argument("--pack", default=None, metavar="ID", help="pack id or pack folder")
    q.add_argument("--json", action="store_true")
    q.set_defaults(run=_cmd_icons_list)
    q = icons.add_parser(
        "check", help="check a pack folder: sanitizer and vocabulary coverage. Exit 1 on an error"
    )
    q.add_argument("folder", metavar="DIR", help="folder with pack.yaml and one <id>.svg per icon")
    q.add_argument(
        "--strict",
        action="store_true",
        help="also the design rules of the built-in packs and full vocabulary coverage",
    )
    q.add_argument("--verbose", "-v", action="store_true", help="with --strict: one line per icon")
    q.set_defaults(run=_cmd_icons_check)
    q = icons.add_parser("sheet", help="draw every icon of a pack at 16, 24 and 48 px as SVG")
    q.add_argument("--pack", required=True, metavar="ID", help="pack id or pack folder")
    q.add_argument("--theme", default="paper", help="theme name or a theme file. Default: paper")
    q.add_argument("--columns", type=int, default=6)
    q.add_argument("--output", "-o", default=None, help="output file. Default: standard output")
    q.set_defaults(run=_cmd_icons_sheet)

    p = sub.add_parser(
        "plan",
        help="read the config file of a research tool and draw the plan of the run, with checks",
    )
    p.add_argument("config", help="config file, for example a pipeline TOML or a run YAML")
    p.add_argument(
        "--adapter",
        required=True,
        metavar="NAME",
        help="adapter name (see `okasa adapters`). There is no guessing from the suffix",
    )
    p.add_argument(
        "--call",
        default=None,
        metavar="FILE",
        help="call arguments that select the run (dscim). Default: <name>.call.yaml beside CONFIG",
    )
    p.add_argument(
        "--inspect",
        action="store_true",
        help="read small reachable files (manifests, tables, headers) and test that paths exist",
    )
    p.add_argument(
        "--view",
        choices=list(PLAN_VIEWS),
        default="canvas",
        help="canvas (interactive HTML), svg, png, pdf, spec (the derived spec as YAML), "
        "checks (a table), plan (plan.json), prov (W3C PROV records, one per output file, "
        "into the folder -o) or rocrate (ro-crate-metadata.json into the folder -o). "
        "Default: canvas",
    )
    p.add_argument(
        "--bind",
        action="append",
        default=[],
        metavar="NODE=PATH",
        help="with --view plan, prov or rocrate: read this file for a node, not the one the config "
        "names",
    )
    p.add_argument("--json", action="store_true", help="with --view checks: print JSON")
    p.add_argument("--layout", "-l", default=None, help="layout name (see `okasa layouts`)")
    p.add_argument("--detail", choices=["full", "minimal"], default="full")
    p.add_argument(
        "--theme",
        default=None,
        help="theme name or a theme file. Default: paper, and print with --preset",
    )
    p.add_argument("--icons", default=None, metavar="PACK", help="icon pack id or folder")
    p.add_argument("--width", type=float, default=None, help="target width in pixels, e.g. 700")
    p.add_argument(
        "--preset",
        default=None,
        metavar="NAME",
        help="lay the figure out at a journal size, with its type and line weights ("
        + ", ".join(_preset_names())
        + "). Writes SVG (size in mm), PDF or PNG and a .legend.txt beside it. "
        "Default theme: print",
    )
    p.add_argument(
        "--width-mm",
        type=float,
        default=None,
        metavar="MM",
        help="with --preset: the width in mm. Required for the presets whose size is not verified",
    )
    p.add_argument(
        "--collapse",
        default=None,
        metavar="GROUPS",
        help="fold function groups into one node each, for example 2.0,3.0",
    )
    p.add_argument(
        "--option", "-O", action="append", default=[], metavar="KEY=VALUE", help="layout option"
    )
    p.add_argument(
        "--scale", type=float, default=2.0, help="PNG only: image pixels per figure pixel"
    )
    p.add_argument(
        "--publish",
        default=None,
        metavar="DIR",
        help="write a publish folder of the plan instead of one view (see `okasa export`)",
    )
    _share_options(p)
    p.add_argument("--output", "-o", default=None, help="output file. Default: standard output")
    p.add_argument(
        "--watch",
        action="store_true",
        help="redraw when the watched files change, with one status line. Ctrl-C stops",
    )
    _sites_option(p)
    p.set_defaults(run=_cmd_plan, style="clean")

    p = sub.add_parser(
        "show",
        help="print the text view of a plan: of a config file or of a stamped output",
    )
    p.add_argument(
        "target",
        help="a config file, or an output that holds a plan: Zarr, NetCDF, "
        "Parquet, SVG, a file with a .plan.json sidecar, or a plan.json",
    )
    p.add_argument(
        "--adapter",
        default=None,
        metavar="NAME",
        help="adapter of a config file. Default: read from the sections of the config",
    )
    p.add_argument("--call", default=None, metavar="FILE", help="call arguments (dscim)")
    p.add_argument(
        "--inspect",
        action="store_true",
        help="read real sizes, lazily, from the config and from the files it names",
    )
    p.add_argument(
        "--bind",
        action="append",
        default=[],
        metavar="NODE=PATH",
        help="read this file for a node in place of the one the config names",
    )
    level = p.add_mutually_exclusive_group()
    level.add_argument("--brief", action="store_true", help="the steps only")
    level.add_argument("--math", action="store_true", help="add the full formula of each step")
    p.add_argument("--json", action="store_true", help="print the plan as JSON (plan.json)")
    fit = p.add_mutually_exclusive_group()
    fit.add_argument(
        "--width",
        type=int,
        default=None,
        metavar="COLUMNS",
        help="wrap the shape column so step lines fit this width. Default: the terminal "
        "width on a terminal, else wide",
    )
    fit.add_argument("--wide", action="store_true", help="one line per step, never wrapped")
    p.add_argument("--output", "-o", default=None, help="output file. Default: standard output")
    p.add_argument(
        "--watch",
        action="store_true",
        help="redraw when the watched files change, with one status line. Ctrl-C stops",
    )
    _sites_option(p)
    p.set_defaults(run=_cmd_show)

    p = sub.add_parser(
        "methods",
        help="print a paragraph for the methods section of a paper, built from a plan",
    )
    p.add_argument(
        "target",
        help="a config file, or an output that holds a plan: Zarr, NetCDF, "
        "Parquet, SVG, a file with a .plan.json sidecar, or a plan.json",
    )
    p.add_argument(
        "--adapter",
        default=None,
        metavar="NAME",
        help="adapter of a config file. Default: read from the sections of the config",
    )
    p.add_argument("--call", default=None, metavar="FILE", help="call arguments (dscim)")
    p.add_argument(
        "--inspect",
        action="store_true",
        help="read real sizes, lazily, from the config and from the files it names",
    )
    p.add_argument(
        "--bind",
        action="append",
        default=[],
        metavar="NODE=PATH",
        help="read this file for a node in place of the one the config names",
    )
    p.add_argument(
        "--verbose",
        action="store_true",
        help="add the config keys with their values, and the full SHA-256 of the config file",
    )
    p.add_argument("--output", "-o", default=None, help="output file. Default: standard output")
    _sites_option(p)
    p.set_defaults(run=_cmd_methods)

    p = sub.add_parser(
        "diff",
        help="compare two runs: config, input hashes, shapes, sizes and steps",
    )
    p.add_argument("a", help="run A: a stamped output, a plan.json, or a config with --adapter")
    p.add_argument("b", help="run B, in the same forms")
    p.add_argument("--adapter", default=None, metavar="NAME", help="adapter of config files")
    p.add_argument("--call-a", default=None, metavar="FILE", help="call arguments of A (dscim)")
    p.add_argument("--call-b", default=None, metavar="FILE", help="call arguments of B (dscim)")
    p.add_argument("--inspect", action="store_true", help="read sizes and hashes from the files")
    p.add_argument("--json", action="store_true", help="print the diff as JSON")
    p.add_argument(
        "--figure",
        action="store_true",
        help="draw the flow of B with the changed steps marked: .svg, .png, or .html for the "
        "interactive viewer, with -o",
    )
    p.add_argument(
        "--layout", "-l", default="mission", help="layout of the figure. Default: mission"
    )
    p.add_argument("--detail", choices=["full", "minimal"], default="full")
    p.add_argument("--theme", default="paper")
    p.add_argument("--width", type=float, default=None, help="target width in pixels, e.g. 700")
    p.add_argument("--scale", type=float, default=2.0, help="PNG only: pixels per figure pixel")
    p.add_argument(
        "--option", "-O", action="append", default=[], metavar="KEY=VALUE", help="layout option"
    )
    p.add_argument("--output", "-o", default=None, help="output file. Default: standard output")
    _sites_option(p)
    p.set_defaults(run=_cmd_diff)

    p = sub.add_parser(
        "needs",
        help="list the files a run needs: sources and derived files, with hashes and status",
    )
    p.add_argument(
        "target",
        help="a stamped output, a plan.json, a config file with --adapter, or a manifest or dry "
        "run of cil_regionalization",
    )
    p.add_argument("--adapter", default=None, metavar="NAME", help="adapter of a config file")
    p.add_argument("--call", default=None, metavar="FILE", help="call arguments (dscim)")
    p.add_argument("--inspect", action="store_true", help="read real sizes of a config's files")
    p.add_argument(
        "--depth",
        type=int,
        default=1,
        metavar="N",
        help="with --plans: follow each source to the plan that made it, N levels. 0 turns it off",
    )
    _needs_options(p, plans_required=False)
    p.set_defaults(run=_cmd_needs, bind=[])

    p = sub.add_parser(
        "who-needs",
        help="list the plans that reference a file, by path or by bytes",
    )
    p.add_argument("file", help="one file on disk")
    _needs_options(p, plans_required=True)
    p.set_defaults(run=_cmd_who_needs)

    p = sub.add_parser(
        "orphans",
        help="list the files under a folder that no known plan references. okasa deletes nothing",
    )
    p.add_argument("folder", help="one folder on disk")
    p.add_argument(
        "--no-recurse", action="store_true", help="look only at the files of the folder itself"
    )
    _needs_options(p, plans_required=True)
    p.set_defaults(run=_cmd_orphans)

    p = sub.add_parser(
        "annotate",
        help="add notes and Slurm records to the plan of an output",
        description="Add annotations to the plan of a stamped output or a plan.json, and write "
        "the plan back the way it was stamped. Exit 0 on success, 2 on an error.",
    )
    p.add_argument("target", help="a stamped output or a plan.json")
    p.add_argument("--step", default=None, metavar="ID", help="step id or number. Default: the run")
    p.add_argument(
        "--set", action="append", default=[], metavar="KEY=VALUE", help="a JSON value, else text"
    )
    p.add_argument("--unset", action="append", default=[], metavar="KEY", help="remove a key")
    p.add_argument(
        "--slurm",
        default=None,
        metavar="JOBID|auto",
        help="read the record of a job, task or step with sacct (123, 123_4, 123.batch). "
        "auto reads the stored job id",
    )
    p.add_argument(
        "--slurm-file", default=None, metavar="FILE", help="saved sacct --parsable2 text"
    )
    p.add_argument(
        "--slurm-include",
        action="append",
        default=[],
        metavar="FIELD",
        help="store a column outside the allowlist, for example Account",
    )
    p.add_argument(
        "--retry",
        action="store_true",
        help="with --slurm and --step: keep the record of the step and add the job as a retry "
        "of some of its tasks. The tasks are the array task ids of the job",
    )
    p.add_argument(
        "--retry-of",
        default=None,
        metavar="TASK",
        help="the task ids a retry ran again, such as 7 or 3,7. Needed when the retry is not "
        "an array job. Implies --retry",
    )
    p.add_argument("--slurm-retries", type=int, default=5, help="waits while the job is not over")
    p.add_argument("--slurm-wait", type=float, default=30.0, help="seconds between two tries")
    _sites_option(p)
    p.set_defaults(run=_cmd_annotate)

    p = sub.add_parser(
        "multiples",
        help="draw the same flow for several configs or plans in one grid, with the "
        "differences from the first marked",
    )
    p.add_argument(
        "inputs",
        nargs="+",
        metavar="INPUT",
        help="two or more: a config with --adapter, a plan.json or a stamped output. "
        "The first is the reference",
    )
    p.add_argument("--adapter", default=None, metavar="NAME", help="adapter of config files")
    p.add_argument(
        "--names", default=None, metavar="a,b,c", help="panel names. Default: the file stems"
    )
    p.add_argument(
        "--sizes",
        choices=["dims", "bytes"],
        default="dims",
        help="under each step: the size of the dimension it makes, or the bytes of its output",
    )
    p.add_argument("--inspect", action="store_true", help="read sizes from the files of configs")
    p.add_argument(
        "--preset",
        default=None,
        metavar="NAME",
        help="draw at a journal size ("
        + ", ".join(_preset_names())
        + "), with panel letters. Writes a .legend.txt beside the file. Theme default: print",
    )
    p.add_argument(
        "--width-mm",
        type=float,
        default=None,
        metavar="MM",
        help="with --preset: the width in mm. Required for the presets whose size is not verified",
    )
    p.add_argument("--theme", default=None, help="theme name. Default: paper, print with --preset")
    p.add_argument(
        "--width", type=float, default=None, help="figure width in pixels. Default: two panels"
    )
    p.add_argument("--scale", type=float, default=2.0, help="PNG only: pixels per figure pixel")
    p.add_argument("--output", "-o", default=None, help="output file: .svg, .pdf or .png")
    _sites_option(p)
    p.set_defaults(run=_cmd_multiples)

    p = sub.add_parser("adapters", help="list the config adapters and the schema each follows")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=_cmd_adapters)
    return parser


def _short_help(parser: argparse.ArgumentParser) -> str:
    """The usage line, the commands with their one-line help and a pointer."""
    rows = []
    for action in parser._subparsers._group_actions[0]._choices_actions:  # type: ignore[union-attr]
        rows.append((action.dest, action.help or ""))
    width = max(len(name) for name, _ in rows)
    lines = [parser.format_usage().rstrip(), "", "commands:"]
    lines += [f"  {name.ljust(width)}  {text}" for name, text in rows]
    lines += ["", "Run okasa COMMAND --help for the options of a command."]
    return "\n".join(lines)


@contextmanager
def _experimental_notes() -> Iterator[None]:
    """Print an experimental warning as ``okasa: experimental: <text>``."""
    from okasa._experimental import ExperimentalWarning

    show = warnings.showwarning

    def note(
        message: Warning | str,
        category: type[Warning],
        filename: str,
        lineno: int,
        file: TextIO | None = None,
        line: str | None = None,
    ) -> None:
        if issubclass(category, ExperimentalWarning):
            print(f"okasa: experimental: {message}", file=sys.stderr)
        else:
            show(message, category, filename, lineno, file, line)

    with warnings.catch_warnings():
        warnings.showwarning = note
        yield


def main(argv: Sequence[str] | None = None, console: Console | None = None) -> int:
    """Run the command line interface. Return the exit code.

    ``console`` is the terminal the brand mark prints on. Default: standard output.
    """
    parser = _parser()
    args = parser.parse_args(argv)
    console = console or stdout_console()
    if args.version:
        print_version(__version__, console)
        raise SystemExit(0)
    if not getattr(args, "run", None):
        if console.is_terminal:
            console.print(banner(__version__, console))
            console.print()
            console.print(_short_help(parser), markup=False, highlight=False)
        else:
            print(f"okasa {__version__}")
            print(_short_help(parser))
        return 0
    if console.is_terminal:
        console.print(header(__version__, console, args.command))
    try:
        with _experimental_notes():
            if getattr(args, "watch", False):
                from okasa.watch import watch

                return watch(args, args.run)
            from okasa.provenance.files import use_sites

            with use_sites(getattr(args, "sites", None)):
                return int(args.run(args))
    except (ValueError, FileNotFoundError, ImportError, KeyError) as error:
        message = error.args[0] if isinstance(error, KeyError) and error.args else error
        print(f"okasa: {message}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
