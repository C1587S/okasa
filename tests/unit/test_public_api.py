"""The public API and the CLI are frozen. A change here is deliberate.

The snapshot holds the names of ``__all__`` of each public module and the commands and flags of
the command line. A removed name fails. An added name fails too, so each addition reaches the
stability page.
"""

from __future__ import annotations

import argparse
import importlib
import inspect

import pytest

import okasa
import okasa.adapters
import okasa.glyphs
import okasa.icons
import okasa.layouts
import okasa.nodetypes
from okasa.cli import _parser
from okasa.provenance import prov
from okasa.provenance.model import PLAN_FORMAT, PLAN_FORMAT_VERSION, plan_schema
from okasa.provenance.needs import needs_schema
from okasa.provenance.stamp import ATTRIBUTE

PUBLIC: dict[str, list[str]] = {
    "okasa": [
        "Check",
        "ExperimentalWarning",
        "Figure",
        "Flow",
        "FlowSpec",
        "Grid",
        "Layout",
        "PresentationWarning",
        "RunSet",
        "SCHEMA_VERSION",
        "SpecError",
        "VariantSet",
        "VariantSetSpec",
        "WorkedExample",
        "__version__",
        "available_layouts",
        "available_themes",
        "build_scene",
        "json_schema",
        "load",
        "load_runs",
        "load_theme",
        "open",
        "register",
        "register_node_type",
        "render_svg",
        "resolve",
        "resolve_variants",
    ],
    "okasa.spec": [
        "ArraySpec",
        "CodeRef",
        "ConfigRef",
        "ContainerSpec",
        "DataNode",
        "DimensionSpec",
        "Edge",
        "ExecSpec",
        "ExternalNode",
        "FlowSpec",
        "ForceHints",
        "FormulaCase",
        "FormulaCases",
        "Group",
        "InspectorSection",
        "LayoutHints",
        "Node",
        "NodeTypeSpec",
        "OpNode",
        "Provenance",
        "Resources",
        "RunRecord",
        "RunSet",
        "SpecError",
        "StageSpec",
        "StorageSpec",
        "SymbolSpec",
        "Transform",
        "VariableSpec",
        "Variant",
        "VariantSetSpec",
        "ViewHints",
        "dumps",
        "dumps_runs",
        "from_dict",
        "json_schema",
        "load_runs",
        "load_spec",
        "loads",
        "save_spec",
        "to_dict",
    ],
    "okasa.semantics": [
        "BoundData",
        "ChangeKind",
        "Check",
        "Dim",
        "DimChange",
        "EdgeView",
        "GroupView",
        "Issue",
        "Link",
        "LinkKind",
        "NodeView",
        "Row",
        "RowChange",
        "SemanticModel",
        "Status",
        "Track",
        "TrackStep",
        "VariantSetModel",
        "VariantView",
        "apply_transform",
        "resolve",
        "resolve_variants",
        "worst_status",
    ],
    "okasa.layouts": [
        "DETAILS",
        "Detail",
        "LEVELS",
        "Layout",
        "NEEDS",
        "Support",
        "TRACK_KINDS",
        "available_layouts",
        "get_layout",
        "installed_layout",
        "layouts_for",
        "missing_needs",
        "register",
        "support",
        "support_matrix",
    ],
    "okasa.scene": [
        "Box",
        "Canvas",
        "Circle",
        "Glyph",
        "Group",
        "Item",
        "Line",
        "Outline",
        "Path",
        "Polygon",
        "Port",
        "Rect",
        "SIZE",
        "Scene",
        "Span",
        "Style",
        "Text",
        "Viewport",
        "data_box",
        "edge",
        "ellipsize",
        "footer",
        "op_symbol",
        "text_width",
        "title_block",
        "wrap",
    ],
    "okasa.glyphs": [
        "GlyphContext",
        "available_glyphs",
        "dim_color",
        "draw_glyph",
        "expand_glyphs",
        "register_glyph",
        "register_svg_glyph",
    ],
    "okasa.backends": ["to_svg"],
    "okasa.testing": [
        "check_scene",
        "check_svg",
        "count_elements",
        "element_attributes",
        "text_overlaps",
    ],
    "okasa.themes": [
        "Colors",
        "FAMILIES",
        "Fonts",
        "MARKS",
        "Marks",
        "PRESETS",
        "Prefers",
        "ROLES",
        "Radius",
        "RampColors",
        "Role",
        "RoleStyle",
        "Space",
        "StatusColors",
        "Strokes",
        "Theme",
        "TypeMap",
        "available_themes",
        "default_role_map",
        "load_theme",
        "theme_schema",
    ],
    "okasa.icons": [
        "BUILTIN_PACKS",
        "ENTRY_POINT_GROUP",
        "ICON_SIZES",
        "Icon",
        "IconError",
        "IconPack",
        "IconWarning",
        "PackCheck",
        "PackFile",
        "PackIcon",
        "activate",
        "available_packs",
        "check_pack",
        "contact_sheet",
        "get_pack",
        "icon_resolver",
        "load_pack",
        "pack_schema",
        "place_icon",
        "read_pack",
        "resolve_icon",
        "sanitize_icon",
    ],
    "okasa.nodetypes": [
        "BUILTIN_TYPES",
        "DEFAULT_SYMBOL",
        "ENTRY_POINT_GROUP",
        "EXEC_FIELDS",
        "FieldValue",
        "KIND_GLYPHS",
        "KIND_SHAPES",
        "Pictogram",
        "Presentation",
        "STORAGE_FIELDS",
        "SectionRows",
        "UnknownNodeTypeError",
        "check_field",
        "check_types",
        "effective_glyph",
        "field_text",
        "node_types",
        "parse_field",
        "presentation",
        "register_node_type",
        "resolve_field",
    ],
    "okasa.adapters": [
        "Adapter",
        "AdapterError",
        "AdapterResult",
        "ConfigFile",
        "SourceFile",
        "available_adapters",
        "detect_adapter",
        "detect_document",
        "get_adapter",
        "read",
        "register_adapter",
    ],
    "okasa.provenance": [
        "Annotations",
        "Output",
        "PLAN_FORMAT",
        "PLAN_FORMAT_VERSION",
        "PlanArray",
        "PlanDim",
        "PlanDocument",
        "PlanGroup",
        "Step",
        "Transform",
        "build_plan",
        "capture_env",
        "concept_plan",
        "find_plan",
        "load_plan",
        "methods_paragraph",
        "parse_sacct",
        "plan",
        "plan_for",
        "plan_schema",
        "private_plan",
        "record_from_rows",
        "rocrate_metadata",
        "run_sacct",
        "runs_from_plan",
        "spec_plan",
        "stamp",
        "write_rocrate",
    ],
    "okasa.data": ["DataRef", "open"],
    "okasa.widget": ["FlowWidget"],
    "okasa.adapters.cil_documents": [
        "DIM_NOTATION",
        "INPUT_NOTATION",
        "NOTATION",
        "Notation",
        "claims",
        "document_plan",
        "read_document",
    ],
    "okasa.adapters.contracts": [
        "ANNOTATION_KEYWORDS",
        "Contract",
        "DRAFT",
        "Registry",
        "RegistryOp",
        "SUPPORTED_KEYWORDS",
        "SchemaError",
        "Version",
        "derive_dryrun",
        "dump",
        "load_contract",
        "strip_measurements",
        "validate",
    ],
    "okasa.worked": ["Checked", "WorkedError", "check"],
}

EXPERIMENTAL = {"okasa.adapters.cil_documents", "okasa.adapters.contracts", "okasa.worked"}
NEEDS_EXTRA = {"okasa.data", "okasa.widget"}

COMMANDS: dict[str, list[str]] = {
    "": ["--help", "--version"],
    "render": [
        "--bind",
        "--caption",
        "--collapse",
        "--detail",
        "--format",
        "--help",
        "--html",
        "--html-basic",
        "--icons",
        "--layout",
        "--link",
        "--mode",
        "--option",
        "--output",
        "--preset",
        "--runs",
        "--scale",
        "--sites",
        "--style",
        "--theme",
        "--variant",
        "--watch",
        "--width",
        "--width-mm",
    ],
    "export": [
        "--bind",
        "--caption",
        "--detail",
        "--help",
        "--icons",
        "--layout",
        "--link",
        "--mode",
        "--option",
        "--publish",
        "--runs",
        "--scale",
        "--theme",
        "--variant",
        "--width",
    ],
    "inspect": ["--format", "--help", "--html", "--json", "--svg", "--theme", "--width"],
    "schema": ["--help", "--kind", "--output"],
    "layouts": ["--help", "--json", "--matrix", "--options"],
    "glyphs": ["--excalidrawlib", "--help", "--icons", "--style", "--theme"],
    "icons list": ["--help", "--json", "--pack"],
    "icons check": ["--help", "--strict", "--verbose"],
    "icons sheet": ["--columns", "--help", "--output", "--pack", "--theme"],
    "plan": [
        "--adapter",
        "--bind",
        "--call",
        "--caption",
        "--collapse",
        "--detail",
        "--help",
        "--icons",
        "--inspect",
        "--json",
        "--layout",
        "--link",
        "--option",
        "--output",
        "--preset",
        "--publish",
        "--scale",
        "--sites",
        "--theme",
        "--view",
        "--watch",
        "--width",
        "--width-mm",
    ],
    "show": [
        "--adapter",
        "--bind",
        "--brief",
        "--call",
        "--help",
        "--inspect",
        "--json",
        "--math",
        "--output",
        "--sites",
        "--watch",
        "--wide",
        "--width",
    ],
    "methods": [
        "--adapter",
        "--bind",
        "--call",
        "--help",
        "--inspect",
        "--output",
        "--sites",
        "--verbose",
    ],
    "diff": [
        "--adapter",
        "--call-a",
        "--call-b",
        "--detail",
        "--figure",
        "--help",
        "--inspect",
        "--json",
        "--layout",
        "--option",
        "--output",
        "--scale",
        "--sites",
        "--theme",
        "--width",
    ],
    "needs": [
        "--adapter",
        "--call",
        "--depth",
        "--hash-limit",
        "--help",
        "--inspect",
        "--json",
        "--no-hash",
        "--output",
        "--plans",
        "--root",
        "--sites",
    ],
    "who-needs": [
        "--hash-limit",
        "--help",
        "--json",
        "--no-hash",
        "--output",
        "--plans",
        "--root",
        "--sites",
    ],
    "orphans": [
        "--hash-limit",
        "--help",
        "--json",
        "--no-hash",
        "--no-recurse",
        "--output",
        "--plans",
        "--root",
        "--sites",
    ],
    "annotate": [
        "--help",
        "--set",
        "--sites",
        "--slurm",
        "--slurm-file",
        "--slurm-include",
        "--slurm-retries",
        "--slurm-wait",
        "--step",
        "--unset",
    ],
    "multiples": [
        "--adapter",
        "--help",
        "--inspect",
        "--names",
        "--output",
        "--preset",
        "--scale",
        "--sites",
        "--sizes",
        "--theme",
        "--width",
        "--width-mm",
    ],
    "adapters": ["--help", "--json"],
}

CHOICES: dict[tuple[str, str], list[str]] = {
    ("render", "detail"): ["full", "minimal"],
    ("render", "mode"): ["concept", "inspect"],
    ("render", "format"): [
        "dot",
        "excalidraw",
        "html",
        "html-basic",
        "mermaid",
        "pdf",
        "png",
        "svg",
    ],
    ("export", "detail"): ["full", "minimal"],
    ("export", "mode"): ["concept", "inspect"],
    ("schema", "kind"): [
        "all",
        "cil-dryrun",
        "cil-manifest",
        "flow",
        "needs",
        "pack",
        "plan",
        "state",
        "theme",
        "variants",
        "view",
        "worked-example",
    ],
    ("plan", "view"): ["canvas", "checks", "pdf", "plan", "png", "prov", "rocrate", "spec", "svg"],
    ("plan", "detail"): ["full", "minimal"],
    ("diff", "detail"): ["full", "minimal"],
}


def _subparsers(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


def _options(parser: argparse.ArgumentParser) -> set[str]:
    return {
        option
        for action in parser._actions
        if not isinstance(action, argparse._SubParsersAction)
        for option in action.option_strings
    }


def _find(path: str) -> argparse.ArgumentParser:
    parser = _parser()
    for part in path.split():
        parser = _subparsers(parser)[part]
    return parser


@pytest.mark.parametrize("name", sorted(PUBLIC))
def test_public_names_match_the_snapshot(name: str) -> None:
    try:
        module = importlib.import_module(name)
    except ImportError:
        if name in NEEDS_EXTRA:
            pytest.skip(f"{name} needs its extra")
        raise
    assert sorted(module.__all__) == sorted(PUBLIC[name])
    for item in PUBLIC[name]:
        assert hasattr(module, item), f"{name}.{item}"


def test_the_experimental_modules_are_in_the_snapshot() -> None:
    assert set(PUBLIC) >= EXPERIMENTAL


def test_the_cli_keeps_its_commands_and_flags() -> None:
    commands = set(_subparsers(_parser()))
    top = {path.split()[0] for path in COMMANDS if path}
    assert top <= commands
    assert {"icons", "gallery"} <= commands
    assert set(_subparsers(_find("icons"))) >= {"list", "check", "sheet"}
    for path, flags in COMMANDS.items():
        assert set(flags) <= _options(_find(path)), path


def test_the_cli_keeps_the_values_of_its_flags() -> None:
    for (command, dest), values in CHOICES.items():
        parser = _find(command)
        found = [a for a in parser._actions if a.dest == dest and a.choices]
        assert found, (command, dest)
        assert set(values) <= set(found[0].choices), (command, dest)


def test_frozen_identifiers() -> None:
    assert ATTRIBUTE == "okasa_plan"
    assert PLAN_FORMAT == "okasa.plan"
    assert PLAN_FORMAT_VERSION == 1
    assert plan_schema()["$id"] == "urn:x-okasa:plan:1"
    assert needs_schema()["$id"] == "urn:x-okasa:needs:1"
    assert prov.NAMESPACES["okasa"] == "urn:x-okasa:ns#"
    assert okasa.nodetypes.ENTRY_POINT_GROUP == "okasa.node_types"
    assert okasa.icons.ENTRY_POINT_GROUP == "okasa.icon_packs"
    for module, group in (
        (okasa.layouts, "okasa.layouts"),
        (okasa.glyphs, "okasa.glyphs"),
        (okasa.adapters, "okasa.adapters"),
    ):
        assert f'group="{group}"' in inspect.getsource(module)
