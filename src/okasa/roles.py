"""Semantic roles of dimensions. Shared by specs, semantics and themes.

This module is internal.
"""

from __future__ import annotations

from functools import lru_cache
from importlib import resources
from typing import Literal, get_args

import yaml

__all__ = ["ROLES", "Role", "default_role_map"]

Role = Literal[
    "spatial",
    "target",
    "time",
    "ensemble",
    "scenario",
    "statistic",
    "category",
    "physical",
    "other",
]

#: All semantic roles, in legend order.
ROLES: tuple[str, ...] = get_args(Role)


@lru_cache(maxsize=1)
def _role_map() -> dict[str, str]:
    text = resources.files("okasa").joinpath("roles.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(text) or {}
    bad = {name: role for name, role in data.items() if role not in ROLES}
    if bad:
        raise ValueError(f"roles.yaml maps to unknown roles: {bad}")
    return {str(name).lower(): str(role) for name, role in data.items()}


def default_role_map() -> dict[str, str]:
    """Return a copy of the default map from dimension name to role."""
    return dict(_role_map())
