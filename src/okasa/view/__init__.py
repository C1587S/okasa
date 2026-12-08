"""The interactive view: the payload contract and what builds it.
This package is internal.

``okasa.view.payload`` is the contract between Python and the interactive
viewer.
"""

from okasa.view.build import build_view
from okasa.view.payload import (
    PAYLOAD_VERSION,
    SHAPES,
    ViewOptions,
    ViewPayload,
    ViewState,
    view_schema,
)

__all__ = [
    "PAYLOAD_VERSION",
    "SHAPES",
    "ViewOptions",
    "ViewPayload",
    "ViewState",
    "build_view",
    "view_schema",
]
