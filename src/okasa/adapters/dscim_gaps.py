"""What the plan of a DSCIM run does not state, and the steps before the tool.
This module is internal.

The adapter draws one run of ``run_ssps``. It never skips a key or a choice in silence. A key it
does not know is an ``unknown-key`` gap. A value it does not know is an ``unknown-op`` gap. A
feature it knows and cannot draw correctly is a ``not-modelled`` gap. An input made by steps
nobody declared is an ``upstream`` gap.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from okasa.adapters._config import AdapterError

if TYPE_CHECKING:
    from okasa.adapters.dscim import _Dscim

#: Keys of the call file: the arguments of ``run_ssps`` and the side declaration of producers.
PRODUCED_KEY = "produced_by"
#: The inputs that other tools make before DSCIM, with the words a gap uses for each.
PRODUCED_NODES = {
    "sector_damages": "The sector damages were",
    "socioec": "The socioeconomic variables of the preprocessing were",
    "econ": "The economic variables were",
    "gmst": "The GMST table was",
    "fair": "The FaIR temperatures were",
    "conversion": "The pulse conversion was",
}
PRODUCER_KEYS = frozenset({"title", "source", "by", "note"})
#: Keys of the run file, of ``paths`` and of a sector that the adapter reads (note 2.2).
RUN_KEYS = frozenset({"paths", "econdata", "sectors", "global_parameters"})
PATH_KEYS = frozenset({"reduced_damages_library", "ssp_damage_function_library"})
ECON_KEYS = frozenset({"global_ssp", "USA_ssp"})
SECTOR_KEYS = frozenset({"formula", "sector_path", "delta", "histclim"})
#: Keys of a run file shared with run_rff. run_ssps never reads them (dscim@e900e00
#: utils/menu_runs.py:136-167), so they get a note on the plan and no gap.
IGNORED_BY_SSPS = (
    "rffdata",
    "rff_climate",
    "paths.rff_results",
    "paths.rff_damage_function_library",
)
IGNORED_CITE = "dscim@e900e00 utils/menu_runs.py:136-167"
_CLIMATE = re.compile(r"^AR\d+_ssp_climate$")
_RESULTS = re.compile(r"^AR\d+_ssp_results$")


def check_producers(data: dict[str, Any], target: str) -> None:
    """Refuse a malformed ``produced_by`` of the call file."""
    produced = data.get(PRODUCED_KEY) or {}
    if not isinstance(produced, dict):
        raise AdapterError(f"call file {target}: produced_by is a table of node ids to lists")
    for node, items in produced.items():
        if node not in PRODUCED_NODES:
            raise AdapterError(
                f"call file {target}: produced_by names {node}. It names "
                f"{', '.join(PRODUCED_NODES)}"
            )
        if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
            raise AdapterError(f"call file {target}: produced_by.{node} is a list of steps")
        for item in items:
            bad = sorted(set(item) - PRODUCER_KEYS)
            if bad or not isinstance(item.get("title"), str):
                raise AdapterError(
                    f"call file {target}: a step of produced_by.{node} has a title and "
                    f"the keys {', '.join(sorted(PRODUCER_KEYS - {'title'}))}"
                    + (f". It has {', '.join(bad)}" if bad else "")
                )
            if item.get("source", "declared") not in ("declared", "unknown"):
                raise AdapterError(
                    f"call file {target}: source of a step of produced_by.{node} is declared "
                    f"or unknown"
                )


def producers_of(call: dict[str, Any] | None) -> dict[str, list[dict[str, Any]]]:
    """The steps the call file declares before the tool, by node id."""
    out: dict[str, list[dict[str, Any]]] = {}
    for node, items in ((call or {}).get(PRODUCED_KEY) or {}).items():
        out[node] = [
            {
                "title": item["title"],
                "source": item.get("source", "declared"),
                "by": item.get("by"),
                "note": item.get("note"),
            }
            for item in items
        ]
    return out


def _d() -> Any:
    """The adapter module, imported late: it imports this module."""
    from okasa.adapters import dscim

    return dscim


class _Gaps:
    def __init__(self, b: _Dscim) -> None:
        self.b = b
        self.items: list[dict[str, Any]] = []

    def add(self, kind: str, text: str, *, step: str | None = None, key: str | None = None) -> None:
        entry: dict[str, Any] = {"kind": kind, "text": text}
        if step is not None:
            entry["step"] = step
        if key is not None:
            entry["key"] = key
        self.items.append(entry)


def ignored_keys(b: _Dscim) -> list[str]:
    """The keys of the run file that belong to another entry point, in the order of the list."""
    paths = b.data.get("paths")
    found = [k for k in IGNORED_BY_SSPS if "." not in k and k in b.data]
    found += [
        k
        for k in IGNORED_BY_SSPS
        if k.startswith("paths.") and isinstance(paths, dict) and k[6:] in paths
    ]
    return found


def ignored_note(keys: list[str]) -> str:
    """The note of the plan for keys that run_ssps does not read."""
    return (
        f"The run file sets {', '.join(keys)}. run_rff reads them and run_ssps does not, so the "
        f"plan draws no step for them ({IGNORED_CITE})."
    )


def gaps_of(b: _Dscim) -> list[dict[str, Any]]:
    """Every gap of the plan of ``b``, in a fixed order."""
    g = _Gaps(b)
    _unknown_keys(g)
    _unknown_values(g)
    _selection(g)
    _not_drawn(g)
    _upstream(g)
    return g.items


def _unknown_keys(g: _Gaps) -> None:
    b = g.b
    note = "The adapter does not know it. If it names a step, the plan does not show it."
    d = _d()
    for key in b.call or {}:
        if key not in (*d.CALL_ARGUMENTS, PRODUCED_KEY):
            g.add("unknown-key", f"The call file sets {key}. {note}", key=str(key))
    for key in b.data:
        if key not in RUN_KEYS and key not in IGNORED_BY_SSPS and not _CLIMATE.match(str(key)):
            g.add("unknown-key", f"The run file sets {key}. {note}", key=str(key))
    paths = b.data.get("paths")
    for key in paths if isinstance(paths, dict) else ():
        if (
            key not in PATH_KEYS
            and f"paths.{key}" not in IGNORED_BY_SSPS
            and not _RESULTS.match(str(key))
        ):
            g.add("unknown-key", f"The run file sets paths.{key}. {note}", key=f"paths.{key}")
    econ = b.data.get("econdata")
    for key in econ if isinstance(econ, dict) else ():
        if key not in ECON_KEYS:
            g.add("unknown-key", f"The run file sets econdata.{key}. {note}", key=f"econdata.{key}")
    for name in [b.formula_sector] if b.formula_sector else list(b.sectors):
        table = b.sectors.get(name)
        for key in table if isinstance(table, dict) else ():
            if key not in SECTOR_KEYS:
                where = f"sectors.{name}.{key}"
                g.add("unknown-key", f"The run file sets {where}. {note}", key=where)
    for key in b.gp:
        if key not in d.RECIPE_KEYS and key not in d.INJECTED:
            g.add(
                "unknown-key",
                f"The run file sets global_parameters.{key}. The tool keeps it as an attribute "
                f"and the adapter does not know it. {note}",
                key=f"global_parameters.{key}",
            )
    for key in b.climate:
        if key not in (*d.CLIMATE_REQUIRED, *d.CLIMATE_OPTIONAL, *d.CLIMATE_INJECTED):
            where = f"{b.climate_key}.{key}"
            g.add("unknown-key", f"The run file sets {where}. {note}", key=where)
    subset = b.gp.get("subset_dict")
    for key in subset if isinstance(subset, dict) else ():
        if key not in d.ECON_COORDINATES:
            where = f"global_parameters.subset_dict.{key}"
            g.add(
                "unknown-key",
                f"The run file sets {where}, which is not a coordinate of the economic data. "
                f"It cuts the damages if they hold that coordinate. The plan draws the cut on the "
                f"economic data only.",
                step="econ",
                key=where,
            )


def _unknown_values(g: _Gaps) -> None:
    b = g.b
    d = _d()
    DISCOUNT_TYPES, FAIR_AGGREGATIONS = d.DISCOUNT_TYPES, d.FAIR_AGGREGATIONS
    FIT_TYPES, RECIPE_DEFAULTS, RECIPES = d.FIT_TYPES, d.RECIPE_DEFAULTS, d.RECIPES

    menu = (b.call or {}).get("menu_discs")
    for pair in menu if isinstance(menu, list) else ():
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            continue
        if pair[0] not in RECIPES:
            g.add(
                "unknown-op",
                f"The call file names the recipe {pair[0]}. The adapter knows "
                f"{', '.join(RECIPES)}.",
                key="menu_discs",
            )
        if pair[1] not in DISCOUNT_TYPES:
            g.add(
                "unknown-op",
                f"The call file names the discount type {pair[1]}. The adapter knows the eight "
                f"types of the note.",
                key="menu_discs",
            )
    fit = b.gp.get("fit_type", RECIPE_DEFAULTS["fit_type"])
    if fit not in FIT_TYPES:
        g.add(
            "unknown-op",
            f"The run file sets fit_type {fit}. The adapter knows {', '.join(FIT_TYPES)}, so it "
            f"states no pooling for the fit.",
            step="fit",
            key="global_parameters.fit_type",
        )
    aggregation = b.gp.get("fair_aggregation", RECIPE_DEFAULTS["fair_aggregation"])
    if not isinstance(aggregation, list):
        g.add(
            "not-modelled",
            "fair_aggregation is not a list. The plan draws the marginal damages with no "
            "aggregation.",
            step="md",
            key="global_parameters.fair_aggregation",
        )
    for name in b.fa:
        if name not in FAIR_AGGREGATIONS:
            g.add(
                "unknown-op",
                f"fair_aggregation names {name}. The adapter knows "
                f"{', '.join(FAIR_AGGREGATIONS)}, so the marginal damages leave it out.",
                step="md",
                key="global_parameters.fair_aggregation",
            )
    method = b.gp.get("ext_method", RECIPE_DEFAULTS["ext_method"])
    if method != RECIPE_DEFAULTS["ext_method"]:
        g.add(
            "unknown-op",
            f"The run file sets ext_method {method}. The adapter knows global_c_ratio only, "
            f"and the fit extrapolates the coefficients by it.",
            step="fit",
            key="global_parameters.ext_method",
        )
    if b.gases is None:
        g.add(
            "not-modelled",
            "gases is not a list, so the plan selects no gas.",
            step="fair_prep",
            key=f"{b.climate_key}.gases",
        )
    if b.scenarios is None:
        g.add(
            "not-modelled",
            "emission_scenarios is not a list, so the plan selects no scenario.",
            step="fair_prep",
            key=f"{b.climate_key}.emission_scenarios",
        )
    weitzman = b.gp.get("weitzman_parameter", RECIPE_DEFAULTS["weitzman_parameter"])
    if not isinstance(weitzman, list) or not weitzman:
        g.add(
            "not-modelled",
            "weitzman_parameter is not a list of values, so the plan states no bottom code "
            "dimension.",
            step="cons",
            key="global_parameters.weitzman_parameter",
        )


def _selection(g: _Gaps) -> None:
    """A choice of the run that the call file leaves open. The plan draws every alternative."""
    b = g.b
    if b.call is None:
        g.add(
            "not-modelled",
            "The run file alone does not select the run. No call file was read, so the plan "
            "draws every recipe and discount type and states no pulse year, eta, rho or sector.",
            key="menu_discs",
        )
        return
    open_ = []
    named = _named_pair(b)
    if b.recipe is None and not (named and named[0] not in _d().RECIPES):
        open_.append("recipe")
    if b.dtype is None and not (named and named[1] not in _d().DISCOUNT_TYPES):
        open_.append("discount type")
    if b.pulse is None:
        open_.append("pulse year")
    if b.eta is None or b.rho is None:
        open_.append("eta and rho")
    if b.sector is None:
        open_.append("sector")
    if b.ar is None:
        open_.append("AR")
    if b.usa is None:
        open_.append("USA")
    names = {
        "recipe": "menu_discs",
        "discount type": "menu_discs",
        "pulse year": "pulse_years",
        "eta and rho": "eta_rhos",
        "sector": "sectors",
        "AR": "AR",
        "USA": "USA",
    }
    for item in open_:
        many = _lists_many(b.call, names[item])
        g.add(
            "not-modelled",
            f"The call file does not select one {item}: "
            + (
                f"{names[item]} lists more than one. The run loops over them and the plan draws "
                f"one run."
                if many
                else f"{names[item]} is missing or not valid."
            )
            + " The plan draws the alternatives and states no change that depends on it.",
            key=names[item],
        )
    masks = b.call.get("masks")
    if isinstance(masks, list) and len(masks) > 1:
        g.add(
            "not-modelled",
            "The call file lists more than one mask. The run loops over them and the plan draws "
            "none of them.",
            key="masks",
        )


def _named_pair(b: _Dscim) -> tuple[Any, Any] | None:
    """The one pair of menu_discs, whatever it holds, or None."""
    menu = (b.call or {}).get("menu_discs")
    pair = menu[0] if isinstance(menu, list) and len(menu) == 1 else None
    return (pair[0], pair[1]) if isinstance(pair, (list, tuple)) and len(pair) == 2 else None


def _lists_many(call: dict[str, Any], name: str) -> bool:
    value = call.get(name)
    return isinstance(value, list) and len(value) > 1


def _not_drawn(g: _Gaps) -> None:
    """A feature the adapter reads and cannot draw in the right order."""
    b = g.b
    d = _d()
    CONSTANT, EULER, RECIPE_DEFAULTS = d.CONSTANT, d.EULER, d.RECIPE_DEFAULTS

    call = b.call
    if call is not None:
        order = call.get("order")
        if order != "scc":
            g.add(
                "not-modelled",
                "The run takes order "
                + (str(order) if order is not None else "damage_function (the default)")
                + ". The plan draws the scc order, so it draws steps that the run does not take.",
                step="scc",
                key="order",
            )
        dims = call.get("fair_dims_list")
        beyond = [
            d
            for item in (dims if isinstance(dims, list) else [])
            for d in (item if isinstance(item, list) else [item])
            if d != "simulation"
        ]
        if beyond:
            g.add(
                "not-modelled",
                f"fair_dims_list names {', '.join(str(d) for d in beyond)}. The plan aggregates "
                f"the marginal damages over simulation only.",
                step="md",
                key="fair_dims_list",
            )
        masks = call.get("masks")
        named = [m for m in masks if isinstance(m, str)] if isinstance(masks, list) else []
        if named and "ecs_mask_path" in b.climate:
            g.add(
                "not-modelled",
                "The call file names a mask and the climate keys hold ecs_mask_path. The mask "
                "selects FaIR simulations and the plan draws no mask step.",
                step="fair_prep",
                key="masks",
            )
    if b.fit_type == "quantreg":
        g.add(
            "not-modelled",
            "fit_type quantreg changes the SCC path (full_uncertainty_iqr, calculate_scc, "
            "stat_uncertainty_iqr). The plan draws the path of the ols fit with a quantile axis.",
            step="scc",
            key="global_parameters.fit_type",
        )
    if b._loaded_fit():
        g.add(
            "not-modelled",
            "The fit is skipped and the coefficients are read from files. The plan draws the "
            "fit step.",
            step="fit",
            key="global_parameters.damage_function_path",
        )
    formula = b.rec.value(f"sectors.{b.formula_sector}.formula") if b.formula_sector else None
    if (
        b.gp.get("clip_gmsl", RECIPE_DEFAULTS["clip_gmsl"]) is True
        or "gmsl_fair_path" in b.climate
        or (isinstance(formula, str) and "gmsl" in formula)
    ):
        g.add(
            "not-modelled",
            "The run uses sea level (clip_gmsl, gmsl_fair_path or a formula with gmsl). The plan "
            "draws no GMSL input.",
            step="fit",
            key=f"{b.climate_key}.gmsl_path",
        )
    if isinstance(b.gp.get("fair_aggregation"), list) and not b.fa:
        g.add(
            "not-modelled",
            "fair_aggregation is empty, so the collapsed discount factors and SCC do not run. "
            "The uncollapsed SCC, marginal damages and discount factors do. The plan draws the "
            "collapsed path.",
            step="md",
            key="global_parameters.fair_aggregation",
        )
    if b.dtype is not None and b.dtype not in EULER:
        what = (
            "For a constant type the scc path still calls stream_discount_factors, whose "
            "builder has no constant branch (main_recipe.py:331-333, 1269-1343), so the run is "
            "not shown to finish. The plan draws the discount factors"
            if b.dtype in CONSTANT
            else f"The plan states no change of dimensions of the discount factors of {b.dtype}"
        )
        g.add("not-modelled", what + ".", step="dfac", key="menu_discs")


def _upstream(g: _Gaps) -> None:
    """Inputs that other tools made, with no producer declared (rule 8)."""
    b = g.b
    for node, who in PRODUCED_NODES.items():
        items = b.producers.get(node) or []
        if not items:
            g.add("upstream", f"{who} made by steps this plan does not show.", step=node)
        for item in items:
            if item["source"] == "unknown":
                g.add(
                    "upstream",
                    f"A step before the tool is not described: {item['title']}.",
                    step=node,
                )
