"""Icon packs: fixed pictograms of concepts, in built-in and user packs.
Submodules are internal. Import from this package.

A pack is a folder with ``pack.yaml`` and one ``<id>.svg`` per icon. Three
packs are built in: ``geometric`` (forms, the default), ``math`` (notation)
and ``open`` (pictograms). A user pack loads from a folder with
:func:`load_pack` or ships through the entry point group ``okasa.icon_packs``.
Every file passes a strict SVG profile and is normalized to the grid.

A node chooses an icon by a vocabulary id that resolves in the active pack
(``raster``), or by ``pack:id`` (``storms:storm``)::

    import okasa as dt
    from okasa.icons import load_pack

    load_pack("examples/icon_pack_storms")  # pack id "storms"
    flow = dt.Flow("Synthetic storm ensemble")
    flow.data("storms", dims=["storm", "time"], icon="storms:storm")
    flow.data("grid", dims=["lat", "lon"], concept="raster")  # icon "raster" of the active pack
    flow.to_svg("storms.svg", "graph", icons="open")

Layouts fill ``FaceContext.icons`` with :func:`icon_resolver` and draw an
icon with :func:`place_icon`.
"""

from okasa.icons.draw import ICON_SIZES, contact_sheet, place_icon
from okasa.icons.model import Icon, IconError, IconPack, IconWarning, PackFile, PackIcon
from okasa.icons.registry import (
    BUILTIN_PACKS,
    ENTRY_POINT_GROUP,
    activate,
    available_packs,
    get_pack,
    icon_resolver,
    load_pack,
    read_pack,
    resolve_icon,
)
from okasa.icons.rules import PackCheck, check_pack
from okasa.icons.sanitize import sanitize_icon

__all__ = [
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
]


def pack_schema() -> dict[str, object]:
    """Return the JSON Schema of ``pack.yaml``."""
    schema = PackFile.model_json_schema()
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$comment": "okasa icon pack file (pack.yaml), format 1",
        **schema,
        "title": "Okasa icon pack",
    }
