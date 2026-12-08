"""Node shapes. Shared by specs, node types and the view payload.

This module is internal.
"""

from __future__ import annotations

from typing import Literal, get_args

__all__ = ["SHAPES", "Shape"]

Shape = Literal[
    "rect",  # plain rectangle
    "card",  # rounded card. Default for data
    "pill",  # stadium. Default for operations
    "circle",
    "diamond",  # decision
    "hexagon",  # event or case
    "cylinder",  # storage
    "stack",  # stack of cards: an array of items or of jobs
    "document",  # folded corner: code or a file outside the repository
    "folder",  # card with a tab: a job
    "chip",  # compute node
    "frame",  # container that wraps other nodes
]

#: Every node shape, in a fixed order.
SHAPES: tuple[str, ...] = get_args(Shape)
