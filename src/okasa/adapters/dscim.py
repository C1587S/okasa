"""Adapter for the run YAML of DSCIM ``run_ssps``, with its call arguments.
This module is internal.

The flow follows ClimateImpactLab/dscim at e900e00 node for node. Keys, defaults,
choices, checks and messages follow the same commit. The tool is never imported or run.

The run YAML alone does not select a run. The recipe, the discount type, the
pulse year, eta and rho are arguments of ``run_ssps``. They come from a side
file ``<name>.call.yaml`` next to the config, or from ``call=``. Without it the
choices stay open.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from okasa.adapters import Adapter, AdapterResult, ConfigFile, SourceFile, register_adapter
from okasa.adapters._config import (
    NOT_READ,
    AdapterError,
    Plan,
    Recorder,
    file_info,
    parse_yaml,
    sha256,
    status_of,
    synthetic,
    text,
    words,
    yaml_lines,
)
from okasa.adapters.dscim_gaps import (
    PRODUCED_KEY,
    check_producers,
    gaps_of,
    ignored_keys,
    ignored_note,
    producers_of,
)
from okasa.flow import Flow
from okasa.semantics.model import Status
from okasa.spec.io import from_dict
from okasa.spec.models import FlowSpec

__all__ = ["Dscim", "call_file_for"]

FOLLOWS = "dscim@e900e00"
REPOSITORY = "ClimateImpactLab/dscim"
COMMIT = "e900e00f8081ab4f3e1f33f686d8c69840e2faac"
ENTRY = "run_ssps"

RECIPES = ("adding_up", "risk_aversion", "equity")
#: The eight discount types (note 2.3) in their families (note 2.9).
DISCOUNT_TYPES = (
    "constant",
    "constant_model_collapsed",
    "constant_gwr",
    "naive_ramsey",
    "euler_ramsey",
    "naive_gwr",
    "euler_gwr",
    "gwr_gwr",
)
CONSTANT = ("constant", "constant_model_collapsed", "constant_gwr")
EULER = ("euler_ramsey", "euler_gwr")
FIT_TYPES = ("ols", "quantreg")
FAIR_AGGREGATIONS = ("ce", "mean", "gwr_mean", "median", "median_params")
#: Keys that run_ssps injects. They must not be in global_parameters (note 2.2).
INJECTED = (
    "econ_vars",
    "climate_vars",
    "formula",
    "discounting_type",
    "sector",
    "ce_path",
    "save_path",
    "eta",
    "rho",
    "fair_dims",
)
CLIMATE_REQUIRED = ("gmst_path", "gmsl_path", "gmst_fair_path", "damages_pulse_conversion_path")
CLIMATE_OPTIONAL = ("gmsl_fair_path", "ecs_mask_path", "base_period", "emission_scenarios", "gases")
CLIMATE_INJECTED = ("pulse_year", "ecs_mask_name")
DEFAULT_SCENARIOS = ["ssp119", "ssp126", "ssp245", "ssp460", "ssp370", "ssp585"]
#: Last year the FaIR preparation keeps (D@e900e00:src/dscim/menu/simple_storage.py:122, 164).
FAIR_LAST_YEAR = 2300
#: The economic data are cut to ``pulse_year - CUT_LEAD`` through ECON_LAST_YEAR
#: (D@e900e00:src/dscim/menu/simple_storage.py:350, 363).
CUT_LEAD = 2
ECON_LAST_YEAR = 2099
DEFAULT_GASES = ["CO2_Fossil", "CH4", "N2O"]
#: Recipe keys of global_parameters that the note lists, with the defaults it gives.
RECIPE_DEFAULTS: dict[str, Any] = {
    "fit_type": "ols",
    "discrete_discounting": False,
    "ext_method": "global_c_ratio",
    "ext_subset_start_year": 2085,
    "ext_subset_end_year": 2099,
    "ext_end_year": 2300,
    "gdppc_bottom_code": 39.39265060424805,
    "weitzman_parameter": [0.1, 0.5],
    "fair_aggregation": ["ce", "mean", "gwr_mean", "median", "median_params"],
    "clip_gmsl": False,
    "filename_suffix": "",
}
RECIPE_KEYS = (
    *RECIPE_DEFAULTS,
    "subset_dict",
    "scenario_dimensions",
    "quantreg_quantiles",
    "quantreg_weights",
    "full_uncertainty_quantiles",
    "save_files",
    "damage_function_path",
    "scc_quantiles",
    "extrap_formula",
    "sector_path",  # a MainRecipe argument (D@e900e00:src/dscim/menu/main_recipe.py:83)
)
#: Arguments of run_ssps (D@e900e00:src/dscim/utils/menu_runs.py:23-40).
CALL_ARGUMENTS = (
    "sectors",
    "pulse_years",
    "menu_discs",
    "eta_rhos",
    "USA",
    "AR",
    "masks",
    "fair_dims_list",
    "order",
    "regenerate_sccs",
)
#: Rates of the constant types (note 2.3).
DISCRATES = (0.01, 0.015, 0.02, 0.025, 0.03, 0.05)
#: Default lengths of quantreg_quantiles and quantreg_weights: 19 each
#: (D@e900e00:src/dscim/menu/main_recipe.py:144-165).
QUANTREG_DEFAULT = 19
GRID = 100
#: The save_files name of each saved node, and its suffix (note 2.5).
SAVED: dict[str, tuple[str, str]] = {
    "dfpts": ("damage_function_points", "csv"),
    "dfc": ("damage_function_coefficients", "nc4"),
    "dffit": ("damage_function_fit", "nc4"),
    "gc": ("global_consumption", "nc4"),
    "c_ctl": ("global_consumption_no_pulse", "nc4"),
    "c_pulse": ("global_consumption_pulse", "nc4"),
    "mdo": ("marginal_damages", "nc4"),
    "dfac": ("discount_factors", "nc4"),
    "scc": ("scc", "nc4"),
    "usc": ("uncollapsed_sccs", "nc4"),
    "umd": ("uncollapsed_marginal_damages", "nc4"),
    "udf": ("uncollapsed_discount_factors", "nc4"),
}
#: The default save_files: 11 names, without global_consumption_pulse
#: (D@e900e00:src/dscim/menu/main_recipe.py:183-196).
DEFAULT_SAVE_FILES = tuple(name for node, (name, _) in SAVED.items() if node != "c_pulse")
#: The formulas of the 12 allowed strings that the sign-off gives: string 6
#: (D@e900e00:src/dscim/menu/main_recipe.py:68). The other 11 are not in the notes.
KNOWN_FORMULAS = ("damages ~ -1 + anomaly + np.power(anomaly, 2)",)
#: The two formulas clip_gmsl allows, as sets of terms (main_recipe.py:265-269).
CLIP_GMSL_TERMS = (
    frozenset({"-1", "anomaly", "anomaly^2", "gmsl", "gmsl^2"}),
    frozenset({"-1", "gmsl", "gmsl^2"}),
)
#: Coordinates of the econ data that subset_dict can cut (simple_storage.py:341-345).
ECON_COORDINATES = ("ssp", "model", "region", "year")
#: The nine caveats a figure must print.
CAVEATS = {
    "gc": "Global consumption depends on the recipe and on the discount type.",
    "collapsed_pop": "constant_gwr collapses like the gwr types.",
    "dfc": "The damage function coefficients depend on the discount type and on the recipe.",
    "md_ce": "ce takes the certainty equivalent first and the difference second.",
    "md_median_params": "median_params uses no consumption and no Weitzman step.",
    "median": "median comes from the uncollapsed SCCs.",
    "pv": "Constant types add discrate (6 values) and have no factor file.",
    "fit": "emission_scenario is the FaIR file's rcp, not the damage rcp.",
    "doc_call": "menu_discs selects the recipe and the discount type. eta_rhos, pulse_years "
    "and sectors select eta, rho, the pulse year and the sector.",
    "doc_dims": "Dimensions are inferred. Sizes are unknown unless the config fixes them.",
    "gc_ext": "The growth of consumption under equity is capped.",
}
#: Function groups and their titles.
G_INGEST = {"group": "1.0", "group_title": "Ingest"}
G_PREPROCESS = {"group": "2.0", "group_title": "Preprocess"}
G_RECIPE = {"group": "3.0", "group_title": "Recipe"}
G_DAMAGE = {"group": "4.0", "group_title": "Damage function"}
G_PULSE = {"group": "5.0", "group_title": "Climate pulse"}
G_SCC = {"group": "6.0", "group_title": "SCC"}
_NAME_OK = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_AR = re.compile(r"^AR(\d+)_ssp_climate$")


def family(discount_type: str) -> str:
    """The family of a discount type: K, M or G, by the substring tests of the code (note 2.9)."""
    if discount_type == "constant_model_collapsed":
        return "M"
    return "G" if "gwr" in discount_type else "K"


def call_file_for(path: Path) -> Path:
    """The side file of call arguments next to a run YAML: ``<name>.call.yaml``."""
    return path.with_name(f"{path.stem}.call.yaml")


def _refuse_waiter(data: dict[str, Any], path: str) -> None:
    """A YAML of the Waiter schema (note 2.1) is not a run_ssps YAML. Refuse it by name."""
    gp = data.get("global_parameters")
    marks = [
        f"global_parameters.{k}"
        for k in ("menu_type", "discounting_type", "course")
        if isinstance(gp, dict) and k in gp
    ]
    marks += [k for k in ("econvars", "climate") if k in data]
    if marks:
        raise AdapterError(
            f"config {path} follows the Waiter schema of dscim ({', '.join(marks)}), as in "
            f"tests/data/testing_config.yaml. The dscim adapter reads the run YAML of "
            f"utils/menu_runs.run_ssps: paths, econdata, AR<n>_ssp_climate, sectors and "
            f"global_parameters"
        )


@register_adapter("dscim")
class Dscim(Adapter):
    """Run YAML of dscim run_ssps, with the call arguments that select the run."""

    suffixes = (".yaml", ".yml")
    sections = ("global_parameters",)
    follows = FOLLOWS
    calls = True

    def read(self, path: Path, *, inspect: bool = False, call: Path | None = None) -> AdapterResult:
        """Read a run YAML and its call arguments, and return the plan with its checks.

        Parameters
        ----------
        path
            The run YAML of ``run_ssps``.
        inspect
            Test that the reduced damage files exist, and read the chunks of the
            sector damages and the labels of the FaIR file when reachable.
        call
            The side file of call arguments. By default ``<name>.call.yaml``
            next to the run YAML, when it exists.
        """
        raw, body = file_info(path)
        data = parse_yaml(body, str(path))
        _refuse_waiter(data, str(path))
        call_path = call if call is not None else call_file_for(path)
        call_info: ConfigFile | None = None
        call_data: dict[str, Any] | None = None
        call_lines: dict[str, int] = {}
        if call is not None or call_path.exists():
            call_raw, call_body = file_info(call_path)
            call_data = parse_yaml(call_body, str(call_path))
            check_producers(call_data, str(call_path))
            call_lines = yaml_lines(call_body)
            call_info = ConfigFile(str(call_path), sha256(call_raw), "yaml")
        builder = _Dscim(
            str(path), path, data, body, inspect, str(call_path), call_data, call_lines
        )
        flow, checks = builder.build()
        return AdapterResult(
            flow=flow,
            checks=checks,
            config=ConfigFile(str(path), sha256(raw), "yaml"),
            adapter="dscim",
            follows=FOLLOWS,
            call=call_info,
            files=builder.files(),
        )


def _one(value: Any) -> Any:
    """The only element of a list of one, else None."""
    return value[0] if isinstance(value, list) and len(value) == 1 else None


class _Dscim:
    """Derive the plan of one run YAML and its call arguments."""

    def __init__(
        self,
        file: str,
        path: Path,
        data: dict[str, Any],
        body: str,
        inspect: bool,
        call_file: str,
        call: dict[str, Any] | None,
        call_lines: dict[str, int],
    ) -> None:
        self.file = file
        self.path = path
        self.data = data
        self.body = body
        self.inspect = inspect
        self.rec = Recorder(file, data, yaml_lines(body))
        self.call = call
        self.arg = Recorder(call_file, call or {}, call_lines, argument=True)
        self.plan = Plan()
        self.producers = producers_of(call)
        self.gaps: list[dict[str, Any]] = []
        gp = data.get("global_parameters")
        self.gp: dict[str, Any] = gp if isinstance(gp, dict) else {}
        self._selection()

    # ------------------------------------------------------------ facts

    def _selection(self) -> None:
        call = self.call or {}
        pair = _one(call.get("menu_discs"))
        pair = pair if isinstance(pair, (list, tuple)) and len(pair) == 2 else (None, None)
        self.recipe = pair[0] if pair[0] in RECIPES else None
        self.dtype = pair[1] if pair[1] in DISCOUNT_TYPES else None
        self.family = family(self.dtype) if self.dtype else None
        eta_rho = _one(call.get("eta_rhos"))
        eta_rho = (
            eta_rho if isinstance(eta_rho, (list, tuple)) and len(eta_rho) == 2 else (None, None)
        )
        self.eta: Any = eta_rho[0]
        self.rho: Any = eta_rho[1]
        self.pulse = _one(call.get("pulse_years"))
        self.usa = call.get("USA") if isinstance(call.get("USA"), bool) else None
        self.ar, self.ar_note = self._ar(call)
        sectors = self.data.get("sectors")
        self.sectors: dict[str, Any] = sectors if isinstance(sectors, dict) else {}
        called = call.get("sectors")
        self.sector_note = ""
        if isinstance(called, list) and len(called) == 1:
            self.sector: str | None = str(called[0])
        elif called is None and len(self.sectors) == 1:
            self.sector = next(iter(self.sectors))
            self.sector_note = "The call file does not name sectors. The run file holds one."
        else:
            self.sector = None
        self.formula_sector = self.sector[:-4] if self.sector and self.usa is True else self.sector
        fit_type = self.gp.get("fit_type", "ols")
        self.fit_type = fit_type if fit_type in FIT_TYPES else None
        fa = self.gp.get("fair_aggregation", RECIPE_DEFAULTS["fair_aggregation"])
        self.fa: list[str] = [str(a) for a in fa] if isinstance(fa, list) else []
        self.n_md = len([a for a in self.fa if a != "median"])
        order = call.get("order")
        # No order in the call: the plan draws the scc order, as the check says.
        self.scc_order = order is None or order == "scc"
        #: calculate_scc runs for order scc with a non-empty fair_aggregation
        #: (D@e900e00:src/dscim/menu/main_recipe.py:324-331).
        self.runs_scc = self.scc_order and bool(self.fa)
        #: The uncollapsed outputs run unless the fit is quantreg (main_recipe.py:324, 332-335).
        #: Under quantreg only uncollapsed_sccs runs, when "median" is in fair_aggregation.
        self.runs_uncollapsed = self.fit_type != "quantreg"
        self.runs_uncollapsed_sccs = self.runs_uncollapsed or "median" in self.fa
        weitzman = self.gp.get("weitzman_parameter", RECIPE_DEFAULTS["weitzman_parameter"])
        self.n_weitzman = len(weitzman) if isinstance(weitzman, list) and weitzman else None
        quantiles = self.gp.get("quantreg_quantiles")
        self.n_q = len(quantiles) if isinstance(quantiles, list) else QUANTREG_DEFAULT
        climate = self.data.get(f"AR{self.ar}_ssp_climate") if self.ar is not None else None
        self.climate: dict[str, Any] = climate if isinstance(climate, dict) else {}
        gases = self.climate.get("gases", DEFAULT_GASES)
        scenarios = self.climate.get("emission_scenarios", DEFAULT_SCENARIOS)
        self.gases = [str(g) for g in gases] if isinstance(gases, list) else None
        self.scenarios = [str(s) for s in scenarios] if isinstance(scenarios, list) else None

    def _ar(self, call: dict[str, Any]) -> tuple[int | None, str]:
        value = call.get("AR")
        if isinstance(value, int) and not isinstance(value, bool):
            return value, ""
        found = sorted(int(m.group(1)) for k in self.data if (m := _AR.match(str(k))))
        if len(found) == 1:
            return found[0], (
                f"AR is a call argument. The call file does not give it. The run file holds "
                f"AR{found[0]}_ssp_climate only, so the plan reads AR{found[0]} keys."
            )
        return None, "AR is a call argument. It is not given and the run file does not settle it."

    @property
    def end_text(self) -> str:
        """ext_subset_end_year as text, or T when the config gives no integer."""
        end = self.gp.get("ext_subset_end_year", RECIPE_DEFAULTS["ext_subset_end_year"])
        return str(end) if isinstance(end, int) and not isinstance(end, bool) else "T"

    @property
    def fit_years(self) -> int | None:
        """Years of the coefficients and of the fit: the pulse year to ext_end_year, else None.

        The fit runs for each year of ``range(pulse_year, ext_subset_end_year + 1)``, 80 years
        for 2020 to 2099 (D@e900e00:src/dscim/menu/main_recipe.py:529, utils.py:401).
        ``model_outputs`` sets ``fix_global_c = year_start_pred - 1``, the last fit year
        (utils.py:382, called with ``ext_subset_end_year + 1`` at main_recipe.py:550). It
        multiplies the parameters of that year by global consumption of every later year, up
        to the last year of ``global_c`` (utils.py:429-436), and concatenates the result after
        the fitted years (utils.py:439-440). Global consumption runs to ext_end_year
        (main_recipe.py:852). So the coefficients span 2020 to 2300, 281 years.
        A fit read from files states no size.
        """
        end = self.gp.get("ext_end_year", RECIPE_DEFAULTS["ext_end_year"])
        if not isinstance(self.pulse, int) or not isinstance(end, int) or end < self.pulse:
            return None
        return None if self._loaded_fit() else end - self.pulse + 1

    @property
    def cut_years(self) -> int | None:
        """Years of the economic data after the cut: pulse year - 2 to 2099, else None.

        ``cut`` keeps ``slice(pulse_year - 2, 2099)`` of the economic data, so a file that
        starts earlier loses its first years (D@e900e00:src/dscim/menu/simple_storage.py:323-363).
        The count assumes the file covers that window and ends in 2099, as the SSP files do.
        """
        if not isinstance(self.pulse, int) or isinstance(self.pulse, bool):
            return None
        first = self.pulse - CUT_LEAD
        return ECON_LAST_YEAR - first + 1 if first <= ECON_LAST_YEAR else None

    @property
    def consumption_years(self) -> int | None:
        """Years of global consumption: pulse year - 2 to ext_end_year, else None.

        Population is held at its last value from 2100 to ext_end_year, and the product with
        the extrapolated per capita series spans the same years
        (D@e900e00:src/dscim/menu/main_recipe.py:846-855).
        """
        end = self.gp.get("ext_end_year", RECIPE_DEFAULTS["ext_end_year"])
        if not isinstance(self.pulse, int) or not isinstance(end, int) or isinstance(end, bool):
            return None
        first = self.pulse - CUT_LEAD
        return end - first + 1 if first <= end else None

    def _cut(self, transform: dict[str, Any]) -> dict[str, Any]:
        """The transform of the first consumption step, with the year cut of the economic data."""
        if not self.cut_years or not isinstance(self.pulse, int) or "unknown" in transform:
            return transform
        years = list(range(self.pulse - CUT_LEAD, ECON_LAST_YEAR + 1))
        return {**transform, "select": {"year": years}}

    def _years(self, last_key: str) -> list[int] | None:
        """Years from the pulse year to a year of the recipe, or None when either is unknown."""
        last = self.gp.get(last_key, RECIPE_DEFAULTS[last_key])
        if not isinstance(self.pulse, int) or not isinstance(last, int) or last < self.pulse:
            return None
        return list(range(self.pulse, last + 1))

    def _from_pulse(self, transform: dict[str, Any], last_key: str) -> dict[str, Any]:
        """Add the selection of the years from the pulse year, where the code cuts or aligns."""
        years = self._years(last_key)
        return {**transform, "select": {"year": years}} if years else transform

    def _gc_dims(self) -> dict[str, Any]:
        """Dimensions and year size of global consumption, which the family decides.

        K keeps ssp and model, M drops model, G drops both. Every one gains discount_type.
        The extrapolation makes the years after ext_subset_end_year. The transform of the step
        has no word for a longer axis, so the data node states the size.
        """
        keep = {"K": ["ssp", "model"], "M": ["ssp"], "G": []}.get(self.family or "")
        if keep is None or not self.consumption_years:
            return {}
        return {
            "dims": [*keep, "year", "discount_type"],
            "sizes": {"year": self.consumption_years},
        }

    @property
    def climate_key(self) -> str:
        return f"AR{self.ar}_ssp_climate" if self.ar is not None else "AR?_ssp_climate"

    @property
    def results_key(self) -> str:
        return f"paths.AR{self.ar}_ssp_results" if self.ar is not None else "paths.AR?_ssp_results"

    @property
    def econ_key(self) -> str | None:
        if self.usa is True:
            return "econdata.USA_ssp"
        if self.usa is False:
            return "econdata.global_ssp"
        econ = self.data.get("econdata")
        keys = [k for k in ("global_ssp", "USA_ssp") if isinstance(econ, dict) and k in econ]
        return f"econdata.{keys[0]}" if len(keys) == 1 else None

    @property
    def sector_key(self) -> str:
        return f"sectors.{self.sector}" if self.sector else "sectors"

    def files(self) -> dict[str, SourceFile]:
        """The input files the run YAML names, by node. Nothing is read.

        dscim passes relative paths to ``open`` and xarray as they are, so they
        resolve against the working folder (sign-off M3), not the config's folder.
        """
        out: dict[str, SourceFile] = {}
        keys = {
            "sector_damages": f"{self.sector_key}.sector_path",
            "econ": self.econ_key,
            "gmst": f"{self.climate_key}.gmst_path",
            "fair": f"{self.climate_key}.gmst_fair_path",
            "conversion": f"{self.climate_key}.damages_pulse_conversion_path",
        }
        renames = {"fair": {"rcp": "emission_scenario"}}
        for node, key in keys.items():
            if key is None or not self.plan.has(node):
                continue
            value = self.rec.value(key)
            if not isinstance(value, str) or "://" in value:
                continue
            out[node] = SourceFile(str(Path(value).expanduser()), key, renames.get(node, {}))
        return out

    def saved(self, node: str) -> str:
        """The path note of a saved output (note 2.5, and the sign-off M3)."""
        name, suffix = SAVED[node]
        save_files = self.gp.get("save_files")
        results = self.rec.value(self.results_key, "{AR_ssp_results}")
        folder = (
            f"{results}/{self.sector or '{sector}'}/"
            f"{self.pulse if self.pulse is not None else '{pulse_year}'}"
            f"/{self.mask_text}[/fair_collapsed_<dims>]"
        )
        # NAME is the recipe (D@e900e00:src/dscim/menu/baseline.py:7, risk_aversion.py:9,
        # equity.py:10, decorators.py:31).
        recipe = self.recipe or "{recipe}"
        dtype = self.dtype or "{discounting_type}"
        eta = "{eta}" if self.eta is None else str(self.eta)
        rho = "{rho}" if self.rho is None else str(self.rho)
        suffix_text = str(self.gp.get("filename_suffix", ""))
        file = f"{recipe}_{dtype}_eta{eta}_rho{rho}_{name}{suffix_text}.{suffix}"
        if isinstance(save_files, list):
            if name in save_files:
                return f"Written as {folder}/{file}."
            return f"Not written: {name} is not in global_parameters.save_files."
        if name not in DEFAULT_SAVE_FILES:
            return f"Not written by default: {name} is not in the default save_files."
        return f"Written as {folder}/{file}. {name} is in the default save_files."

    @property
    def mask_text(self) -> str:
        """The mask folder: the one mask of the call, unmasked by default, else open."""
        masks = (self.call or {}).get("masks")
        mask = _one(masks)
        if isinstance(mask, str):
            return mask
        # The default mask is unmasked (D@e900e00:src/dscim/utils/menu_runs.py:36-37, 50-53).
        if self.call is not None and (masks is None or masks == [None]):
            return "unmasked"
        return "{mask}"

    def depends(self, *, recipe: bool, discount: bool) -> list[str]:
        """The ``depends on`` caveat of the math style, while a choice is open."""
        open_ = [
            name
            for name, wanted, fixed in (
                ("recipe", recipe, self.recipe is not None),
                ("discount type", discount, self.family is not None),
            )
            if wanted and not fixed
        ]
        return [f"depends on {' and '.join(open_)}"] if open_ else []

    # ------------------------------------------------------------ build

    def build(self) -> tuple[Flow, tuple[Any, ...]]:
        self._preprocess()
        self._recipe_stage()
        self._pulse_stage()
        self._discounting()
        self._choices()
        self._stages()
        self._checks()
        self.gaps = gaps_of(self)
        spec = self._spec()
        flow = Flow.from_spec(spec)
        for check in self.plan.checks:
            flow.check(
                check.label, check.status, node=check.node, detail=check.detail, key=check.key
            )
        return flow, tuple(self.plan.checks)

    def _spec(self) -> FlowSpec:
        name = Path(self.file).name
        caveats = [
            CAVEATS["doc_call"],
            CAVEATS["doc_dims"],
        ]
        if self.call is None:
            caveats.insert(1, "The run file alone does not select the run. No call file was read.")
        if synthetic(self.body):
            caveats.insert(0, "The config is synthetic. It is not a real run.")
        if ignored := ignored_keys(self):
            caveats.append(ignored_note(ignored))
        parts = [
            f"recipe {self.recipe or '?'}",
            f"discount type {self.dtype or '?'}"
            + (f" (family {self.family})" if self.family else ""),
            f"fit {self.fit_type or '?'}",
            f"pulse {self.pulse if self.pulse is not None else '?'}",
            f"sector {self.sector or '?'}",
        ]
        notes = [
            "Dimension orders and year joins are inferred (note 2.15).",
            "Level scale: fits DSCIM poorly. The CE over b comes before the sum over region. "
            "GMST, FaIR and κ are global from the start. MD under median_params is not a "
            "statistic over n. The SCC is a sum over time. β is a model, not regional data.",
        ]
        if self.ar_note:
            notes.append(self.ar_note)
        if self.sector_note:
            notes.append(self.sector_note)
        paths = [self.file] + ([self.arg.file] if self.call is not None else [])
        raw: dict[str, Any] = {
            "id": "plan_"
            + "".join(c if c.isalnum() or c in "_.-" else "_" for c in Path(name).stem),
            "title": f"Plan of {name} · DSCIM {ENTRY}",
            "subtitle": " · ".join(parts),
            "provenance": {
                "repository": REPOSITORY,
                "commit": COMMIT,
                "paths": paths,
                "note": "Derived by okasa.adapters.dscim from the run file and the call file.",
            },
            "schematic": True,
            "dimensions": self._dimensions(),
            "symbols": self._symbols(),
            "caveats": caveats,
            "notes": notes,
            "nodes": self.plan.nodes,
            "edges": self.plan.edges,
            "groups": self.plan.groups,
            "main_path": [
                "sector_damages",
                "reduce",
                "reduced",
                "global_damages",
                "dfpts",
                "fit",
                "dfc",
                "dam_fair",
                "cons",
                "c_ctl",
                "md",
                "mdo",
                *(["pv", "scc"] if self.runs_scc else []),
            ],
            "meta": {
                "plan": {
                    "adapter": "dscim",
                    "follows": FOLLOWS,
                    "entry": ENTRY,
                    "complete": not self.gaps,
                    "gaps": self.gaps,
                    **({"inspect": True} if self.inspect else {}),
                }
            },
        }
        spec = from_dict(raw, origin=self.file)
        assert isinstance(spec, FlowSpec)
        return spec

    def _dimensions(self) -> dict[str, Any]:
        def sized(entry: dict[str, Any], size: int | None) -> dict[str, Any]:
            return {**entry, "size": size} if size else entry

        subset = self.gp.get("subset_dict")
        ssp_label = "shared socioeconomic pathway"
        if isinstance(subset, dict) and isinstance(subset.get("ssp"), list):
            ssp_label += f" (subset_dict: {', '.join(str(s) for s in subset['ssp'])})"
        dims = {
            "batch": {"symbol": "b", "role": "ensemble", "label": "Monte Carlo batch"},
            "gcm": {"symbol": "g", "role": "ensemble", "label": "climate model"},
            "rcp": {"symbol": "p", "role": "scenario", "label": "scenario of the damages"},
            "emission_scenario": sized(
                {
                    "symbol": "e",
                    "role": "scenario",
                    "label": "FaIR emission scenario. The FaIR file calls this coordinate rcp",
                },
                len(self.scenarios) if self.scenarios else None,
            ),
            "ssp": {"symbol": "s", "role": "scenario", "label": ssp_label},
            "model": {"symbol": "m", "role": "scenario", "label": "integrated assessment model"},
            "region": {"symbol": "r", "role": "spatial", "label": "region"},
            "year": {
                "symbol": "t",
                "role": "time",
                "label": "year. The range depends on the pulse year",
            },
            "simulation": {"symbol": "n", "role": "ensemble", "label": "FaIR simulation"},
            "gas": sized(
                {"symbol": "j", "role": "scenario", "label": "gas"},
                len(self.gases) if self.gases else None,
            ),
            "discount_type": {
                "symbol": "d",
                "role": "scenario",
                "label": "discount type, a label of length 1 per run",
                "size": 1,
            },
            "weitzman_parameter": sized(
                {"symbol": "w", "role": "scenario", "label": "Weitzman parameter"}, self.n_weitzman
            ),
            "fair_aggregation": {"symbol": "a", "role": "statistic", "label": "FaIR aggregation"},
            "discrate": {
                "symbol": "k",
                "role": "scenario",
                "label": "rate of the constant types",
                "size": len(DISCRATES),
            },
            "anomaly": {
                "symbol": "z",
                "role": "physical",
                "label": "prediction grid of the fit, 0 to 19.8 by 0.2",
                "size": GRID,
            },
            "pulse_year": {"symbol": "u", "role": "time", "label": "pulse year of the FaIR pulse"},
        }
        # q exists only under quantreg (D@e900e00:src/dscim/utils/utils.py:422).
        if self.fit_type == "quantreg":
            dims["q"] = {
                "symbol": "q",
                "role": "statistic",
                "label": "quantile of the quantile regression",
                "size": self.n_q,
            }
        return dims

    def _symbols(self) -> list[dict[str, Any]]:
        def value(v: Any) -> str | None:
            return None if v is None else text(v)

        bottom = self.gp.get("gdppc_bottom_code", RECIPE_DEFAULTS["gdppc_bottom_code"])
        return [
            {"symbol": "\\eta", "label": "risk aversion. call: eta_rhos", "value": value(self.eta)},
            {
                "symbol": "\\rho",
                "label": "pure rate of time preference. call: eta_rhos",
                "value": value(self.rho),
            },
            {"symbol": "t_0", "label": "pulse year. call: pulse_years", "value": value(self.pulse)},
            {"symbol": "B", "label": "bottom code of GDP per capita", "value": value(bottom)},
            {"symbol": "\\kappa", "label": "damages per pulse unit, per gas"},
            {"symbol": "\\pi", "label": "FaIR run: control or pulse"},
            {"symbol": "K", "label": "family constant, naive_ramsey, euler_ramsey"},
            {"symbol": "M", "label": "family constant_model_collapsed"},
            {"symbol": "G", "label": "family constant_gwr, naive_gwr, euler_gwr, gwr_gwr"},
        ]

    # ------------------------------------------------------------ preprocess

    def _preprocess(self) -> None:
        r = self.rec
        p = self.plan
        s = self.sector_key
        delta = self.rec.value(f"{s}.delta") if self.sector else None
        hist = self.rec.value(f"{s}.histclim") if self.sector else None
        variables: dict[str, Any] = {}
        for name, symbol, key in ((delta, "D", "delta"), (hist, "H", "histclim")):
            if isinstance(name, str) and _NAME_OK.match(name):
                variables[name] = {"symbol": symbol, "label": f"{s}.{key}"}
        sector_path = r.value(f"{s}.sector_path") if self.sector else None
        p.data(
            "sector_damages",
            label=f"Sector damages · {self.sector or '?'}",
            short="sector damages",
            dims=["batch", "rcp", "gcm", "ssp", "model", "region", "year"],
            variables=variables,
            symbol="D,\\ H",
            **G_INGEST,
            level="D1",
            format="zarr"
            if isinstance(sector_path, str) and sector_path.endswith(".zarr")
            else None,
            concept="sector-damages",
            produced_by=self.producers.get("sector_damages"),
            notes=[
                "Dimension order is inferred. Coastal runs have slr for gcm (not traced).",
                *([self.sector_note] if self.sector_note else []),
            ],
            config=r.refs(
                f"{s}.sector_path",
                (f"{s}.delta", {"dim": delta if delta in variables else None}),
                (f"{s}.histclim", {"dim": hist if hist in variables else None}),
            )
            if self.sector
            else [],
        )
        p.data(
            "socioec",
            label="Socioeconomics for preprocessing",
            short="socioec",
            dims=["ssp", "model", "region", "year"],
            variables={"gdppc": {"symbol": "y"}},
            symbol="y",
            **G_INGEST,
            level="D1",
            format="zarr",
            concept="econ-vars",
            produced_by=self.producers.get("socioec"),
            notes=[
                "gdppc comes from the socioec zarr, an argument of reduce_damages. It is not "
                "a key of the run file or an argument of run_ssps. Dimensions inferred."
            ],
        )
        p.op(
            "reduce",
            ["sector_damages", ("socioec", "socioec")],
            label={
                "adding_up": "mean of damages over batch",
                "risk_aversion": "certainty equivalent of consumption over batch",
                "equity": "certainty equivalent of consumption over batch",
            }.get(self.recipe or "", "mean or certainty equivalent over batch, by recipe"),
            short="reduce",
            symbol="\\mathcal{R}_b",
            **G_PREPROCESS,
            level="D1",
            op="bottom code, then the mean or the certainty equivalent over batch",
            transform={"reduce": ["batch"]},
            formula={
                "lhs": "\\mathcal{R}_b(c)",
                "cases": [
                    {"value": "\\operatorname{mean}_b c", "when": "preprocessing recipe adding_up"},
                    {
                        "value": "\\operatorname{CE}_{\\eta;b}\\, c",
                        "when": "preprocessing recipe risk_aversion",
                    },
                    # With quantreg=True the batch is kept
                    # (D@e900e00:src/dscim/preprocessing/preprocessing.py:46-60, 126-130).
                    {"value": "c", "when": "quantreg: no reduction"},
                ],
            },
            notes=[
                "$c^{\\mathrm{cc}} = \\max(y - D, B)$ and $c^{\\mathrm{nc}} = \\max(y + "
                "\\operatorname{mean}_b H - H, B)$.",
                "Keeps the regions common to both inputs. zero=True sets histclim to 0.",
                "Arguments of reduce_damages, not of run_ssps: recipe, reduction (cc or no_cc), "
                "eta, bottom_coding_gdppc, zero and quantreg.",
                "Equity has no branch here. It reads the risk_aversion files.",
            ],
            concept={"adding_up": "mean"}.get(
                self.recipe or "", "certainty-equivalent" if self.recipe else "statistic"
            ),
        )
        lib = r.value("paths.reduced_damages_library", "{reduced_damages_library}")
        folder = f"{lib}/{self.sector or '{sector}'}"
        eta = "{eta}" if self.eta is None else str(self.eta)
        p.data(
            "reduced",
            label="Reduced damages · cc and no_cc",
            short="reduced",
            symbol="c^{\\mathrm{cc}},\\ c^{\\mathrm{nc}}",
            **G_PREPROCESS,
            level="D1",
            format="zarr",
            concept="array-store",
            notes=[
                f"adding_up reads {folder}/adding_up_{{cc,no_cc}}.zarr.",
                f"risk_aversion and equity read {folder}/risk_aversion_{{cc,no_cc}}_eta{eta}.zarr.",
                "The variable in each file is named after the reduction.",
            ],
            config=r.refs("paths.reduced_damages_library"),
        )
        p.edge("reduce", "reduced")

    # ------------------------------------------------------------ recipe and damage function

    def _recipe_stage(self) -> None:
        r = self.rec
        p = self.plan
        fam = self.family
        econ_key = self.econ_key
        econ_path = r.value(econ_key) if econ_key else None
        p.data(
            "econ",
            label=f"Econ variables · {Path(str(econ_path)).name if econ_path else '?'}",
            short="econ · gdp, pop",
            dims=["ssp", "model", "region", "year"],
            variables={"gdp": {"symbol": "Y"}, "pop": {"symbol": "L"}},
            symbol="Y,\\ L",
            **G_INGEST,
            level="D1",
            format="zarr" if isinstance(econ_path, str) and econ_path.endswith("arr") else None,
            concept="econ-vars",
            produced_by=self.producers.get("econ"),
            notes=[
                "Cut to the years pulse year − 2 to 2099 and to global_parameters.subset_dict.",
                "A path that ends in arr opens as zarr. It needs gdp and pop.",
            ],
            config=r.refs(econ_key, "global_parameters.subset_dict")
            if econ_key
            else r.refs("global_parameters.subset_dict"),
        )
        if self.uses_gdppc:
            p.op(
                "gdppc",
                ["econ"],
                label="GDP per capita, bottom-coded",
                **G_RECIPE,
                level="D1",
                short="gdppc",
                symbol="\\max(Y \\,/\\, L, B)",
                op="GDP per capita with a bottom code",
                formula="y_{s,m,r,t} = \\max(Y_{s,m,r,t} \\,/\\, L_{s,m,r,t}, B)",
                concept="transform",
                config=r.refs(
                    (
                        "global_parameters.gdppc_bottom_code",
                        {"default": RECIPE_DEFAULTS["gdppc_bottom_code"]},
                    )
                ),
            )
        collapse = {"K": {}, "M": {"reduce": ["model"]}, "G": {"reduce": ["ssp", "model"]}}
        if self.family != "K":
            p.op(
                "collapsed_pop",
                ["econ"],
                label="collapsed population",
                **G_RECIPE,
                short="collapsed population",
                symbol="L^{c}",
                op="population collapsed by the discount-type family",
                transform=collapse[fam] if fam else {"unknown": True},
                formula={
                    "lhs": "L^{c}",
                    "cases": [
                        {"value": "L_{s,m,r,t}", "when": "d \\in K"},
                        {"value": "\\operatorname{mean}_m L_{s,m,r,t}", "when": "d \\in M"},
                        {"value": "\\operatorname{mean}_{s,m} L_{s,m,r,t}", "when": "d \\in G"},
                    ],
                },
                caveats=[CAVEATS["collapsed_pop"], *self.depends(recipe=False, discount=True)],
                concept="reduce",
            )
        if fam is not None and (fam != "G" or self.recipe is not None):
            if fam == "G" and self.recipe in ("risk_aversion", "equity"):
                damages: dict[str, Any] = {
                    "reduce": ["region", "ssp", "model"],
                    "keepdims": ["ssp", "model"],
                }
            else:
                damages = {"reduce": ["region"]}
        elif self.recipe == "adding_up":
            damages = {"reduce": ["region"]}
        else:
            damages = {"unknown": True}
        p.op(
            "global_damages",
            [
                "reduced",
                ("econ", "pop"),
                "gmst",
                *(["collapsed_pop"] if self.family != "K" else []),
                *(["gdppc"] if self.uses_gdppc else []),
            ],
            label="damage points: sum over region, joined to GMST",
            **G_RECIPE,
            level="D2",
            short="global damages",
            symbol="\\mathcal{D}_r",
            op="recipe aggregation of damages over regions",
            transform=self._cut(damages),
            formula={
                "lhs": "D_{t,s,m,p,g}",
                "cases": [
                    {
                        "value": "\\sum_r (c^{\\mathrm{nc}} - c^{\\mathrm{cc}}) L",
                        "when": "recipe adding_up",
                    },
                    {
                        "value": "\\sum_r (c^{\\mathrm{nc}} - c^{\\mathrm{cc}}) L^{c}",
                        "when": "recipe risk_aversion, files hold the certainty equivalents",
                    },
                    {
                        "value": "(\\operatorname{CE}^{L}_r c^{\\mathrm{nc}} - "
                        "\\operatorname{CE}^{L}_r c^{\\mathrm{cc}}) \\sum_r L^{c}",
                        "when": "recipe equity",
                    },
                ],
            },
            caveats=self.depends(recipe=True, discount=True),
            notes=[
                # Under G, equity takes one joint population-weighted CE over ssp, model and
                # region (D@e900e00:src/dscim/menu/equity.py:14-35).
                "Under family G, risk_aversion takes the certainty equivalent over ssp and model "
                "first. Equity takes one joint population-weighted certainty equivalent over "
                "ssp, model and region. ssp and model become one string label each.",
                "adding_up uses the population of econ. risk_aversion and equity use the "
                "collapsed population. Equity fills missing regions with gdppc.",
            ],
            concept="contract",
        )
        gmst_path = self.climate.get("gmst_path")
        p.data(
            "gmst",
            label=f"GMST anomaly · {Path(str(gmst_path)).name if gmst_path else '?'}",
            short="GMST",
            **G_INGEST,
            dims=["gcm", "rcp", "year"],
            variables={"anomaly": {"symbol": "T"}},
            symbol="T",
            format="csv",
            concept="gmst",
            produced_by=self.producers.get("gmst"),
            level="D1",
            notes=["rcp here is the scenario of the damages."],
            config=r.refs(f"{self.climate_key}.gmst_path"),
        )
        p.data(
            "dfpts",
            label="damage_function_points",
            short="DF points",
            **G_RECIPE,
            level="D2",
            dims=["year", "ssp", "model", "rcp", "gcm"],
            sizes={"year": self.cut_years} if self.cut_years else {},
            variables={"anomaly": {"symbol": "T"}},
            format="csv",
            concept="table",
            caveats=self.depends(recipe=True, discount=True),
            notes=[
                "Global damages merged with GMST on year, gcm and rcp.",
                # Only risk_aversion and equity assign the list string
                # (D@e900e00:src/dscim/menu/risk_aversion.py:57-61, src/dscim/menu/equity.py:69-73).
                # adding_up keeps the ssp values (main_recipe.py:502-509).
                "Anomaly is NaN for SSP1 × rcp85 and SSP5 × rcp45, and for agriculture "
                "ACCESS1-0 × rcp85. Under G, risk_aversion and equity write a list string into "
                "the ssp column, so the SSP rule cannot fire there. adding_up keeps the ssp "
                "values.",
                self.saved("dfpts"),
            ],
        )
        p.edge("global_damages", "dfpts")
        aggregate = {
            "K": {"reduce": ["region"]},
            "M": {"reduce": ["region", "model"]},
            "G": {"reduce": ["region", "ssp", "model"]},
        }
        p.op(
            "gc_agg",
            [
                "econ",
                *(["gdppc"] if self.family in (None, "G") else []),
                *(["collapsed_pop"] if self.family != "K" else []),
            ],
            label="global consumption: sum over region",
            **G_RECIPE,
            level="D2",
            short="aggregate GC",
            symbol="\\mathcal{G}_r",
            op="aggregate consumption by recipe and family",
            transform=self._cut(aggregate[fam]) if fam else {"unknown": True},
            formula={"lhs": "G^{\\mathrm{agg}}", "cases": _gc_cases()},
            caveats=self.depends(recipe=True, discount=True),
            concept="contract",
        )
        # Consumption extrapolation always uses growth_constant after ext_subset_end_year
        # (D@e900e00:src/dscim/menu/main_recipe.py:814-830). The code caps that year at the
        # last year of the series (D@e900e00:src/dscim/utils/utils.py:229-235).
        end = self.end_text
        before = "T - 1" if end == "T" else str(int(end) - 1)
        p.op(
            "gc_ext",
            ["gc_agg", self.pop],
            label=f"extrapolate consumption per capita after {end}",
            **G_RECIPE,
            short="extrapolate GC",
            symbol="\\mathcal{E}_t",
            op="divide by the collapsed population, extrapolate, multiply back",
            transform={"reduce": ["region"], "introduce": {"discount_type": 1}}
            if fam
            else {"unknown": True},
            formula={
                "lhs": "c_t",
                "cases": [
                    {"value": "G^{\\mathrm{agg}}_t \\,/\\, P_t", "when": f"t \\le {end}"},
                    {"value": f"c_{{{end}}} (1 + g)^{{t - {end}}}", "when": f"t > {end}"},
                ],
            },
            caveats=[CAVEATS["gc_ext"], f"extrapolated after {end}"],
            notes=[
                "$P_t = \\sum_r L^{c}_{r,t}$, held at its 2099 value. GC is $c_t P_t$ with a "
                "discount_type label of length 1.",
                f"$g = c_{{{end}}} / c_{{{before}}} - 1$ (growth_constant), with {end} the "
                f"ext_subset_end_year, capped at the last year of the series. "
                f"ext_subset_start_year is not read by this method.",
                "Equity: g is capped by the risk-aversion growth rate of the same discount type, "
                "at ext_subset_end_year only.",
                "If gdp reaches 2300, GC is the sum of gdp over regions for every recipe and type.",
            ],
            concept="extrapolate",
            config=r.refs(
                ("global_parameters.ext_subset_end_year", {"default": 2099}),
                ("global_parameters.ext_end_year", {"default": 2300}),
            ),
        )
        p.data(
            "gc",
            label="global_consumption",
            short="GC",
            symbol="G",
            **G_RECIPE,
            level="D2",
            **self._gc_dims(),
            concept="time-series",
            caveats=[CAVEATS["gc"]],
            notes=[self.saved("gc")],
        )
        p.edge("gc_ext", "gc")
        self._fit()

    def _fit(self) -> None:
        r = self.rec
        p = self.plan
        fam = self.family
        pool = {
            "K": {"reduce": ["rcp", "gcm"]},
            "M": {"reduce": ["rcp", "gcm", "model"], "keepdims": ["model"]},
            "G": {"reduce": ["rcp", "gcm", "ssp", "model"], "keepdims": ["ssp", "model"]},
        }
        transform: dict[str, Any] = dict(pool[fam]) if fam else {"unknown": True}
        if fam and self.fit_type == "quantreg":
            transform["introduce"] = {"q": self.n_q}
        end_text = self.end_text
        formula_key = f"sectors.{self.formula_sector}.formula" if self.formula_sector else "sectors"
        formula = r.value(formula_key) if self.formula_sector else None
        caveats = [CAVEATS["fit"]]
        dims = self.gp.get("scenario_dimensions")
        if isinstance(dims, list) and "rcp" in dims:
            caveats.append(
                "scenario_dimensions holds rcp: the code aligns rcp with emission_scenario by "
                "label (inferred)"
            )
        caveats += self.depends(recipe=False, discount=True)
        loaded = self._loaded_fit()
        if loaded:
            caveats.insert(0, "not run: the coefficients and the fit are read from files")
        p.op(
            "fit",
            ["dfpts", "gc"],
            label="fit the damage function",
            short="fit",
            symbol="D \\sim f(T, \\beta)",
            **G_DAMAGE,
            level="D2",
            op="one fit per year τ on the years τ − 2 to τ + 2",
            transform=self._from_pulse(transform, "ext_subset_end_year"),
            formula={
                "lhs": "\\beta_{d,s,m,\\tau}",
                "cases": [
                    {
                        "value": "\\operatorname{fit}(D_{t,\\ldots} \\sim f(T_{t,\\ldots}))",
                        "when": f"t_0 \\le \\tau \\le {end_text}",
                    },
                    {
                        "value": f"\\beta_{{d,s,m,{end_text}}} G_{{d,s,m,\\tau}} \\,/\\, "
                        f"G_{{d,s,m,{end_text}}}",
                        "when": f"\\tau > {end_text}",
                    },
                ],
            },
            caveats=caveats,
            notes=[
                f"Formula of {self.formula_sector or 'the sector'}: "
                f"{formula if isinstance(formula, str) else '?'} (one of 12 exact strings).",
                "Pooling: K fits per ssp and model and pools rcp and gcm. M fits per ssp and "
                "pools model too. G pools ssp and model too: one fit.",
                "Global consumption enters through the extrapolation after the last fit year.",
                *loaded,
            ],
            concept="fit",
            config=r.refs(
                ("global_parameters.fit_type", {"default": "ols"}),
                formula_key if self.formula_sector else "sectors",
                "global_parameters.scenario_dimensions",
                (
                    "global_parameters.quantreg_quantiles",
                    {"dim": "q" if fam and self.fit_type == "quantreg" else None},
                ),
                # ext_method controls the extrapolation of beta after ext_subset_end_year
                # (D@e900e00:src/dscim/utils/utils.py:420-440).
                ("global_parameters.ext_method", {"default": "global_c_ratio"}),
                ("global_parameters.ext_subset_end_year", {"default": 2099}),
                "global_parameters.damage_function_path",
                *(["paths.ssp_damage_function_library"] if self.camel else []),
            ),
        )
        # The names do not depend on the family: M and G keep ssp and model as labels.
        coefficients = ["year", "ssp", "model", "discount_type"]
        if self.fit_type == "quantreg":
            coefficients.append("q")
        p.data(
            "dfc",
            label="damage_function_coefficients",
            short="DF coefficients",
            **G_DAMAGE,
            level="D2",
            dims=coefficients,
            sizes={"year": self.fit_years} if self.fit_years else {},
            symbol="\\beta",
            format="nc4",
            concept="model",
            caveats=[CAVEATS["dfc"]],
            notes=["One variable per term of the formula.", self.saved("dfc")],
        )
        p.edge("fit", "dfc")
        # dffit is a co-output of the fit: the fitted function on a grid of anomalies
        # (UT:49). Grid: 0 to 19.8 by 0.2, gmsl 0 to 297 by 3.
        p.data(
            "dffit",
            label="damage_function_fit",
            short="DF fit",
            dims=coefficients,
            sizes={"year": self.fit_years} if self.fit_years else {},
            symbol="f(z, \\beta)",
            **G_DAMAGE,
            level="D2",
            format="nc4",
            concept="damage-function",
            notes=[
                "A second output of the fit: f on a grid of anomalies, 100 points. It is not "
                "computed from the coefficients in a separate step.",
                self.saved("dffit"),
            ],
        )
        p.edge("fit", "dffit")

    # ------------------------------------------------------------ climate pulse

    def _pulse_stage(self) -> None:
        r = self.rec
        p = self.plan
        ck = self.climate_key
        fair_path = self.climate.get("gmst_fair_path")
        p.node(
            "external",
            "fair",
            label=f"FaIR temperatures · {Path(str(fair_path)).name if fair_path else '?'}",
            short="FaIR",
            **G_PULSE,
            dims=["gas", "simulation", "emission_scenario", "year", "pulse_year"],
            variables=["control_temperature", "pulse_temperature"],
            system="FaIR",
            produced_by=self.producers.get("fair"),
            concept="climate-pulse",
            level="D1",
            notes=[
                "pulse_temperature has pulse_year. medianparams_{control,pulse}_* have no "
                "simulation. *_gmsl analogues come with gmsl_fair_path.",
                "The FaIR file calls the emission scenario rcp. The plan calls it "
                "emission_scenario. It is not the rcp of the damages.",
            ],
            config=r.refs(f"{ck}.gmst_fair_path", f"{ck}.gmsl_fair_path"),
        )
        select: dict[str, Any] = {"pulse_year": self.pulse if self.pulse is not None else "?"}
        if isinstance(self.pulse, int):
            # Years from the pulse year to 2300, for the base-period anomalies and the damages
            # (D@e900e00:src/dscim/menu/simple_storage.py:122, 164).
            select["year"] = list(range(self.pulse, FAIR_LAST_YEAR + 1))
        if self.gases:
            select["gas"] = self.gases
        if self.scenarios:
            select["emission_scenario"] = self.scenarios
        records = r.refs(
            (f"{ck}.base_period", {"default": [2001, 2010]}),
            (f"{ck}.gases", {"default": DEFAULT_GASES, "dim": "gas" if self.gases else None}),
            (
                f"{ck}.emission_scenarios",
                {
                    "default": DEFAULT_SCENARIOS,
                    "dim": "emission_scenario" if self.scenarios else None,
                },
            ),
        )
        records += self.arg.refs("pulse_years")
        p.op(
            "fair_prep",
            ["fair"],
            label="rebase FaIR temperatures, select gas and scenario",
            short="FaIR selection",
            **G_PULSE,
            symbol="T \\mid_{j,\\,e}",
            op="rebase to base_period, cut to the pulse year to 2300, select gases, scenarios "
            "and the pulse year",
            transform={"select": select},
            notes=[
                "The pulse year is selected and the dimension is removed. "
                "Years are cut to the pulse year to 2300."
            ],
            concept="select",
            level="D1",
            config=records,
        )
        conv = self.climate.get("damages_pulse_conversion_path")
        p.data(
            "conversion",
            label=f"Pulse conversion · {Path(str(conv)).name if conv else '?'}",
            short="conversion",
            **G_INGEST,
            dims=["gas"],
            symbol="\\kappa",
            concept="array-store",
            produced_by=self.producers.get("conversion"),
            notes=[
                "Damages per pulse unit. In the test file it is 1/1e9 · 12.011/44.0098, an "
                "attribute."
            ],
            config=r.refs(f"{ck}.damages_pulse_conversion_path"),
        )
        formula_key = f"sectors.{self.formula_sector}.formula" if self.formula_sector else None
        p.op(
            "dam_fair",
            ["fair_prep", "dfc"],
            label="damages at the FaIR temperatures",
            short="damages under FaIR",
            **G_PULSE,
            level="D2",
            symbol="f(T, \\beta)",
            op="the damage function at the control and pulse temperatures",
            formula="F^{\\pi}_{d,s,m,t,j,n,e} = f(T^{\\pi}_{j,n,e,t}, \\beta_{d,s,m,t})",
            concept="transform",
            config=r.refs(formula_key) if formula_key else [],
        )
        p.op(
            "cons",
            ["gc", "dam_fair"],
            label="consumption net of damages, Weitzman bottom code",
            short="consumption",
            **G_PULSE,
            level="D2",
            symbol="W_w(G - F)",
            op="global consumption minus damages, Weitzman bottom coding",
            transform=self._from_pulse(
                {"introduce": {"weitzman_parameter": self.n_weitzman}}, "ext_end_year"
            ),
            formula="C^{\\pi}_{w,d,s,m,t,j,n,e} = W_w(G_{d,s,m,t} - F^{\\pi}_{d,s,m,t,j,n,e})",
            notes=[
                "Weitzman bottom coding: the threshold is p · GC if p ≤ 1, and p otherwise, with p "
                "the weitzman_parameter value. The power keeps the sign.",
                "Years from the pulse year to 2300. For M, model is one string label. For G, "
                "ssp and model are one string label each (inferred).",
            ],
            concept="transform",
            config=r.refs(
                (
                    "global_parameters.weitzman_parameter",
                    {"default": RECIPE_DEFAULTS["weitzman_parameter"], "dim": "weitzman_parameter"},
                )
            ),
        )
        p.data(
            "c_ctl",
            label="global_consumption_no_pulse",
            short="C ctl",
            **G_PULSE,
            level="D2",
            symbol="C^{\\mathrm{ctl}}",
            format="nc4",
            concept="array-store",
            notes=[
                "no_pulse means the FaIR control. It includes climate damages.",
                self.saved("c_ctl"),
            ],
        )
        p.data(
            "c_pulse",
            label="global_consumption_pulse",
            short="C pulse",
            **G_PULSE,
            level="D2",
            symbol="C^{\\mathrm{pulse}}",
            format="nc4",
            concept="array-store",
            notes=[self.saved("c_pulse")],
        )
        p.edge("cons", "c_ctl")
        p.edge("cons", "c_pulse")
        cases = []
        if "ce" in self.fa:
            cases.append(
                {
                    "value": "\\kappa_j (\\operatorname{CE}_n C^{\\mathrm{ctl}} - "
                    "\\operatorname{CE}_n C^{\\mathrm{pulse}})",
                    "when": "a = \\mathrm{ce}",
                }
            )
        means = [a for a in ("mean", "gwr_mean") if a in self.fa]
        if means:
            cases.append(
                {
                    "value": "\\kappa_j (\\operatorname{mean}_n C^{\\mathrm{ctl}} - "
                    "\\operatorname{mean}_n C^{\\mathrm{pulse}})",
                    "when": "a \\in \\{" + ", ".join(f"\\mathrm{{{a}}}" for a in means) + "\\}",
                }
            )
        if "median_params" in self.fa:
            cases.append(
                {
                    "value": "\\kappa_j (f(T^{\\mathrm{pulse,med}}, \\beta) - "
                    "f(T^{\\mathrm{ctl,med}}, \\beta))",
                    "when": "a = \\mathrm{median_params}",
                }
            )
        caveats = [CAVEATS["md_ce"], CAVEATS["md_median_params"]]
        if not self.fa:
            caveats.append(
                "fair_aggregation is empty: calculate_scc does not run. The uncollapsed outputs "
                "run unless fit_type is quantreg"
            )
        records = r.refs(
            (
                "global_parameters.fair_aggregation",
                {
                    "default": RECIPE_DEFAULTS["fair_aggregation"],
                    "dim": "fair_aggregation" if self.n_md else None,
                },
            )
        )
        records += self.arg.refs("fair_dims_list")
        p.op(
            "md",
            ["c_ctl", "c_pulse", "fair_prep", "dfc", "conversion"],
            label="marginal damages: control minus pulse, per tonne",
            short="marginal damages",
            symbol="\\mathcal{A}_{a;n}",
            **G_PULSE,
            level="D3",
            op="aggregate over the FaIR simulations, one case per fair_aggregation",
            transform={
                "reduce": ["simulation"],
                "introduce": {"fair_aggregation": self.n_md or None},
            },
            formula={"lhs": "\\mathrm{MD}_{a,w,d,s,m,t,j,e}", "cases": cases} if cases else None,
            caveats=caveats,
            notes=[
                "fair_dims is the set of FaIR dimensions aggregated, default simulation.",
                "median_params reads medianparams_{control,pulse}_*. With more than one fair "
                "dimension the code takes a mean over them, although the docstring forbids it. "
                "The result is copied over w.",
                "median is not part of this step.",
            ],
            concept="statistic",
            config=records,
        )
        p.data(
            "mdo",
            label="marginal_damages",
            short="marginal damages",
            symbol="\\mathrm{MD}",
            **G_PULSE,
            level="D3",
            format="nc4",
            concept="marginal-damages",
            notes=[self.saved("mdo")],
        )
        p.edge("md", "mdo")

    # ------------------------------------------------------------ discounting and SCC

    def _discounting(self) -> None:
        r = self.rec
        p = self.plan
        euler = self.dtype in EULER
        constant = self.dtype in CONSTANT
        caveats = self.depends(recipe=False, discount=True)
        if constant:
            caveats.append("constant types: no factor array. The present value uses the six rates")
        records = r.refs(("global_parameters.discrete_discounting", {"default": False}))
        records += self.arg.refs("eta_rhos")
        # Row dfac: gc_ext feeds the naive types and gwr_gwr. The euler types read
        # the consumption under the FaIR control instead. With no type selected, every input shows.
        if euler:
            factor_inputs = ["c_ctl", self.pop, "gc", "dfc", "fair_prep"]
        elif self.dtype is not None and not constant:
            factor_inputs = ["gc_ext"]
        else:
            factor_inputs = ["gc_ext", "c_ctl", self.pop, "gc", "dfc", "fair_prep"]
        p.op(
            "dfac",
            factor_inputs,
            label="discount factors of the discount type",
            short="discount factors",
            **G_SCC,
            level="D3",
            symbol="\\delta",
            op="discount factors of the Ramsey and GWR types",
            transform=self._from_pulse(
                {
                    "reduce": ["region", "simulation"],
                    "introduce": {"fair_aggregation": self.n_md or None},
                }
                if euler
                else {"unknown": True},
                "ext_end_year",
            ),
            formula={
                "lhs": "\\delta_{a,t,\\ldots}",
                "cases": [
                    {"value": "\\delta(c^{\\mathrm{nc}})", "when": "naive_ramsey, naive_gwr"},
                    {
                        "value": "\\operatorname{mean}_{s,m} \\delta(c^{\\mathrm{nr}})",
                        "when": "gwr_gwr",
                    },
                    {
                        "value": "\\delta(\\operatorname{CE}_n C^{\\mathrm{ctl}} \\,/\\, \\bar{P})",
                        "when": "euler types, aggregation ce",
                    },
                    {
                        "value": "\\delta(\\operatorname{mean}_n C^{\\mathrm{ctl}} \\,/\\, "
                        "\\bar{P})",
                        "when": "euler types, aggregation mean",
                    },
                    {
                        "value": "\\operatorname{mean}_n \\delta(C^{\\mathrm{ctl}} \\,/\\, P)",
                        "when": "euler types, aggregation gwr_mean",
                    },
                    {
                        "value": "\\delta((G - f(T^{\\mathrm{ctl,med}}, \\beta)) \\,/\\, \\bar{P})",
                        "when": "euler types, aggregation median_params",
                    },
                ],
            },
            caveats=caveats,
            notes=[
                "$\\delta(c)_t = (c_{t_0} / c_t)^{\\eta} / \\prod_{u=t_0}^{t} (1 + \\rho')$ for t "
                "from the pulse year to ext_end_year. $\\rho' = \\rho$ when discrete_discounting, "
                "else $\\exp(\\rho) - 1$.",
                "$P = \\sum_r L^{c}$, held after 2099. $\\bar{P}$ is its mean over fair_dims when "
                "there is more than one. $c^{\\mathrm{nr}}$ is the naive_ramsey series.",
                "Constant types have no factor array. The SCC step recomputes the factors with "
                "the aggregation of the marginal damages.",
                self.saved("dfac"),
            ],
            concept="discount",
            config=records,
        )
        rates = {"introduce": {"discrate": len(DISCRATES)}} if constant else {}
        run_records = r.refs(
            ("global_parameters.fit_type", {"default": "ols"}),
            (
                "global_parameters.fair_aggregation",
                {"default": RECIPE_DEFAULTS["fair_aggregation"]},
            ),
        )
        if self.runs_scc:
            self._present_value(constant, rates, run_records)
        # The median runs only if "median" is in fair_aggregation
        # (D@e900e00:src/dscim/menu/main_recipe.py:1081-1084).
        median = "median" in self.fa
        if not median and self.runs_scc:
            self._scc(constant, median)
        if self.runs_uncollapsed:
            self._uncollapsed_parts()
        if self.runs_uncollapsed_sccs:
            self._uncollapsed_sccs(rates, run_records)
        if median and self.runs_uncollapsed_sccs:
            self._median()
        if median and self.runs_scc:
            self._scc(constant, median)

    def _present_value(
        self, constant: bool, rates: dict[str, Any], records: list[dict[str, Any]]
    ) -> None:
        """Step 6.5: calculate_scc, for order scc and a non-empty fair_aggregation."""
        p = self.plan
        p.op(
            "pv",
            ["mdo", "dfac"],
            label="discounted sum of marginal damages",
            short="present value",
            **G_SCC,
            level="D3",
            symbol="\\sum_{t \\ge t_0}",
            op="sum over years of factor times marginal damages",
            transform={"reduce": ["year"], **rates},
            formula={
                "lhs": "\\mathrm{SCC}_{a,\\ldots}",
                "cases": [
                    {
                        "value": "\\sum_{t \\ge t_0} \\delta_{a,t,\\ldots} "
                        "\\mathrm{MD}_{a,t,\\ldots}",
                        "when": "Ramsey and GWR types",
                    },
                    {
                        "value": "\\sum_{t \\ge t_0} (1 + k)^{-(t - t_0)} "
                        "\\mathrm{MD}_{a,t,\\ldots}",
                        "when": "constant types, discrete_discounting true",
                    },
                    {
                        "value": "\\sum_{t \\ge t_0} \\exp(-k (t - t_0)) "
                        "\\mathrm{MD}_{a,t,\\ldots}",
                        "when": "constant types, discrete_discounting false",
                    },
                ],
            },
            caveats=[CAVEATS["pv"]],
            notes=[
                f"k is one of {', '.join(str(k) for k in DISCRATES)}.",
                "Runs when order is scc and global_parameters.fair_aggregation is not empty, "
                "under both fit types (main_recipe.py:324-331). It runs next to the uncollapsed "
                "SCCs. It does not replace them.",
            ],
            concept="discount",
            config=records,
        )

    def _uncollapsed_parts(self) -> None:
        """Steps 6.2 and 6.3: they run unless fit_type is quantreg (main_recipe.py:324, 332-335)."""
        p = self.plan
        p.op(
            "umd",
            ["c_ctl", "c_pulse", "conversion"],
            label="marginal damages per simulation",
            short="uncollapsed MD",
            **G_SCC,
            level="D2",
            symbol="\\kappa(C^{\\mathrm{ctl}} - C^{\\mathrm{pulse}})",
            op="difference per FaIR simulation, times the conversion",
            transform={"introduce": {"fair_aggregation": 1}},
            formula="\\mathrm{MD}^{\\mathrm{unc}}_{w,d,s,m,t,j,n,e} = \\kappa_j "
            "(C^{\\mathrm{ctl}} - C^{\\mathrm{pulse}})",
            notes=[
                "fair_aggregation is uncollapsed.",
                "Runs unless global_parameters.fit_type is quantreg (main_recipe.py:324, 332-335).",
                self.saved("umd"),
            ],
            concept="difference",
        )
        p.op(
            "udfac",
            ["c_ctl", self.pop],
            label="discount factors per simulation",
            short="uncollapsed factors",
            **G_SCC,
            level="D2",
            symbol="\\delta(C^{\\mathrm{ctl}} \\,/\\, P)",
            op="discount factors of consumption per simulation",
            transform={"reduce": ["region"]},
            formula="\\delta^{\\mathrm{unc}}_{w,d,s,m,t,j,n,e} = \\delta(C^{\\mathrm{ctl}} \\,/\\, "
            "P)",
            notes=[
                "Written for every type, also the constant and naive types.",
                "Added by the plan. The note draws these factors as a mode of the discount "
                "factors.",
            ],
            concept="discount",
        )
        p.data(
            "udf",
            label="uncollapsed_discount_factors",
            short="uncollapsed DF",
            **G_SCC,
            level="D2",
            format="nc4",
            concept="array-store",
            notes=[self.saved("udf")],
        )
        # uncollapsed_discount_factors is a separate saved output, not an input of the
        # uncollapsed SCCs (D@e900e00:src/dscim/menu/main_recipe.py:1351-1365).
        p.edge("udfac", "udf")

    def _uncollapsed_sccs(self, rates: dict[str, Any], records: list[dict[str, Any]]) -> None:
        """Step 6.4: it runs unless fit_type is quantreg, and under quantreg when median is in
        fair_aggregation (main_recipe.py:324, 326, 1080-1081)."""
        p = self.plan
        inputs = self._uncollapsed_inputs()
        # P = sum_r L^c: the Euler factor sums the collapsed population over regions.
        regions = ["region"] if self.dtype is None or self.dtype in EULER else []
        p.op(
            "upv",
            inputs,
            label="discounted sum per simulation",
            short="uncollapsed PV",
            **G_SCC,
            level="D2",
            symbol="\\sum_{t \\ge t_0} \\delta(C^{\\mathrm{ctl}} / \\sum_r L)\\, \\mathrm{umd}"
            if self.dtype in EULER
            else "\\sum_{t \\ge t_0}",
            op="sum over years per simulation of the factor of the type times marginal damages",
            transform=self._from_pulse(
                {
                    "reduce": ["year", *regions],
                    **(
                        {}
                        if self.runs_uncollapsed and not rates
                        else {
                            "introduce": {
                                **({} if self.runs_uncollapsed else {"fair_aggregation": 1}),
                                **rates.get("introduce", {}),
                            }
                        }
                    ),
                },
                "ext_end_year",
            ),
            formula={"lhs": "\\mathrm{SCC}^{\\mathrm{unc}}_{\\ldots}", "cases": _upv_cases()},
            caveats=self.depends(recipe=False, discount=True),
            config=records,
            notes=[
                # uncollapsed_sccs calls discounted_damages(..., fair_aggregation=["uncollapsed"])
                # and the factor depends on the type (main_recipe.py:1103-1117, 1128-1147,
                # 1268-1285, 1331-1334).
                "The factor is computed for the case uncollapsed. It is not read from the "
                "uncollapsed discount factors.",
                "Added by the plan. The note writes the uncollapsed SCCs as a data node that "
                "reduces t.",
                "Runs unless global_parameters.fit_type is quantreg. Under quantreg it runs "
                "only when median is in global_parameters.fair_aggregation, for the median "
                "(main_recipe.py:324, 326, 1080-1081). It runs next to calculate_scc.",
                *(
                    []
                    if self.runs_uncollapsed
                    else ["The uncollapsed marginal damages are not saved under quantreg."]
                ),
            ],
            concept="discount",
        )
        p.data(
            "usc",
            label="uncollapsed_sccs",
            short="uncollapsed SCC",
            **G_SCC,
            level="D2",
            format="nc4",
            concept="scc",
            notes=[self.saved("usc")],
        )
        p.edge("upv", "usc")

    def _median(self) -> None:
        self.plan.op(
            "median",
            ["usc"],
            label="median over simulations",
            short="median",
            **G_SCC,
            level="D3",
            symbol="\\operatorname{median}_n",
            op="median of the uncollapsed SCCs over fair_dims",
            transform={"reduce": ["simulation"]},
            caveats=[CAVEATS["median"]],
            concept="statistic",
        )

    def _scc(self, constant: bool, median: bool) -> None:
        """The scc output. Without median it follows the present value at once, as the code
        computes the SCC before the uncollapsed outputs."""
        p = self.plan
        names = ["fair_aggregation", "weitzman_parameter", "discount_type", "ssp", "model", "gas"]
        names.append("emission_scenario")
        if self.fit_type == "quantreg":
            names.append("q")
        if constant:
            names.append("discrate")
        p.data(
            "scc",
            label="scc",
            short="SCC",
            **G_SCC,
            level="D3",
            dims=names,
            sizes={"fair_aggregation": len(self.fa)} if self.fa else {},
            symbol="\\mathrm{SCC}",
            format="nc4",
            concept="scc",
            notes=[
                "The marginal-damage aggregations and the median of the uncollapsed SCCs."
                if median
                else "The marginal-damage aggregations. fair_aggregation does not list median, "
                "so the median of the uncollapsed SCCs is not computed.",
                self.saved("scc"),
            ],
        )
        p.edge("pv", "scc")
        if median:
            p.edge("median", "scc")

    @property
    def camel(self) -> bool:
        """True when the selected sector's name holds CAMEL (menu_runs.py:101-113)."""
        return self.sector is not None and "CAMEL" in self.sector

    def _loaded_fit(self) -> list[str]:
        """The note of a fit read from files, or nothing when the fit runs.

        damage_function_path skips the fit. A CAMEL sector sets it from
        paths.ssp_damage_function_library (main_recipe.py:308-313, 727-746,
        menu_runs.py:101-113). The plan keeps the fit node and says so (sign-off D11).
        """
        path = self.gp.get("damage_function_path")
        if path is None and not self.camel:
            return []
        where = "paths.ssp_damage_function_library" if self.camel else text(path)
        eta = "{eta}" if self.eta is None else str(self.eta)
        rho = "{rho}" if self.rho is None else str(self.rho)
        name = f"{self.recipe or '{recipe}'}_{self.dtype or '{discounting_type}'}"
        return [
            f"The fit is skipped. Coefficients and fit are read from {where}/{name}_eta{eta}"
            f"_rho{rho}_damage_function_*.nc4."
        ]

    @property
    def pop(self) -> str | tuple[str, str]:
        """The population a step reads. Family K collapses nothing, so it is L of the econ data."""
        return ("econ", "pop") if self.family == "K" else "collapsed_pop"

    @property
    def pop_id(self) -> str:
        """The node that holds the population a step reads."""
        return "econ" if self.family == "K" else "collapsed_pop"

    @property
    def uses_gdppc(self) -> bool:
        """True when gdppc runs: the gwr branch, or the equity recipe (risk_aversion.py:79-81)."""
        return self.family in (None, "G") or self.recipe in (None, "equity")

    def _uncollapsed_inputs(self) -> list[str]:
        """Inputs of the uncollapsed present value: what the factor of the type reads.

        Constant types use the six rates. Naive types and gwr_gwr discount the consumption
        without climate change. Euler types use the control consumption per capita
        (main_recipe.py:1103-1117, 1268-1285, 1331-1334). An open type draws every input.
        """
        # Under quantreg the marginal damages per simulation are not a step of their own. The
        # present value reads the inputs of that difference.
        first = ["umd"] if self.runs_uncollapsed else ["c_ctl", "c_pulse", "conversion"]
        if self.dtype in CONSTANT:
            return first
        if self.dtype in EULER:
            return [*first, *(["c_ctl"] if "c_ctl" not in first else []), self.pop_id]
        if self.dtype is not None:
            return [*first, "gc_ext"]
        return [*first, "gc_ext", *(["c_ctl"] if "c_ctl" not in first else []), self.pop_id]

    # ------------------------------------------------------------ choices

    def _choices(self) -> None:
        p = self.plan
        menu = self.arg.ref("menu_discs", bare=True)
        line = menu.get("line") if menu else None

        def chose(value: str) -> list[dict[str, Any]]:
            record: dict[str, Any] = {
                "file": self.arg.file,
                "key": "menu_discs",
                "value": value,
                "argument": True,
            }
            if line is not None:
                record["line"] = line
            return [record]

        needs = {
            "adding_up": ["the adding_up cc and no_cc reduced files, made with eta None"],
            "risk_aversion": ["the risk_aversion cc and no_cc reduced files at this eta"],
            "equity": ["the risk_aversion cc and no_cc reduced files at this eta"],
        }
        concepts = {
            "adding_up": "recipe-adding-up",
            "risk_aversion": "recipe-risk-aversion",
            "equity": "recipe-equity",
        }
        for recipe in RECIPES:
            node = f"recipe_{recipe}"
            p.op(
                node,
                label=f"recipe {recipe}",
                short=recipe,
                symbol="\\mathcal{D}_r",
                op={
                    "adding_up": "Baseline",
                    "risk_aversion": "RiskAversionRecipe",
                    "equity": "EquityRecipe",
                }[recipe],
                needs=needs[recipe],
                concept=concepts[recipe],
                config=chose(recipe) if recipe == self.recipe else [],
            )
            p.edge(node, "global_damages", kind="control")
        for kind in ("adding_up", "risk_aversion"):
            node = f"prep_{kind}"
            p.op(
                node,
                label=f"reduce_damages · {kind}",
                short=kind,
                symbol="\\mathcal{R}_b",
                needs=["eta None"]
                if kind == "adding_up"
                else ["no quantreg", "the eta of the menu run"],
                concept=concepts[kind],
            )
            p.edge(node, "reduce", kind="control")
        for dtype in DISCOUNT_TYPES:
            node = f"dt_{dtype}"
            notes = []
            if dtype in CONSTANT:
                notes.append("No factor array. Adds discrate with six rates.")
            if dtype == "constant_gwr":
                notes.append("Collapses like the gwr types, since its name contains gwr.")
            p.op(
                node,
                label=dtype,
                short=f"{dtype} · {family(dtype)}",
                symbol="\\delta",
                notes=notes,
                concept="discount",
                config=chose(dtype) if dtype == self.dtype else [],
            )
            p.edge(node, self.pop_id if self.family != "K" else "dfac", kind="control")
        fit_record = self.rec.ref("global_parameters.fit_type", default="ols")
        for fit in FIT_TYPES:
            node = f"fit_{fit}"
            p.op(
                node,
                label=f"fit_type {fit}",
                short=fit,
                symbol="\\operatorname{fit}",
                op="ordinary least squares" if fit == "ols" else "quantile regression",
                needs=["adding_up preprocessed with quantreg (inferred)"]
                if fit == "quantreg"
                else [],
                notes=[
                    "Changes the SCC path: full_uncertainty_iqr, calculate_scc, "
                    "stat_uncertainty_iqr."
                ]
                if fit == "quantreg"
                else [],
                concept="fit",
                config=[fit_record] if fit == self.fit_type and fit_record else [],
            )
            p.edge(node, "fit", kind="control")

    def _stages(self) -> None:
        p = self.plan
        why_open = "not selected by the run file. call: menu_discs"
        p.group(
            "preprocess",
            "stage",
            [
                "sector_damages",
                "socioec",
                "prep_adding_up",
                "prep_risk_aversion",
                "reduce",
                "reduced",
            ],
            label="Preprocess",
            sublabel="reduce_damages · sectors · paths.reduced_damages_library",
            tag="a",
        )
        p.group(
            "recipe_stage",
            "stage",
            [
                "econ",
                *(["gdppc"] if self.uses_gdppc else []),
                *[f"dt_{d}" for d in DISCOUNT_TYPES],
                *(["collapsed_pop"] if self.family != "K" else []),
                *[f"recipe_{r}" for r in RECIPES],
                "global_damages",
                "gc_agg",
                "gc_ext",
                "gc",
            ],
            label="Recipe",
            sublabel="econdata · call: menu_discs",
            tag="b",
        )
        p.group(
            "damage_function",
            "stage",
            [
                "gmst",
                "dfpts",
                "fit_ols",
                "fit_quantreg",
                "fit",
                "dfc",
                "dffit",
            ],
            label="Damage function",
            sublabel="global_parameters · sectors",
            tag="c",
        )
        p.group(
            "pulse",
            "stage",
            [
                "fair",
                "fair_prep",
                "conversion",
                "dam_fair",
                "cons",
                "c_ctl",
                "c_pulse",
                "md",
                "mdo",
            ],
            label="Climate pulse",
            sublabel=f"{self.climate_key} · call: pulse_years",
            tag="d",
        )
        p.group(
            "discounting",
            "stage",
            [
                n
                for n in ("dfac", "pv", "umd", "udfac", "udf", "upv", "usc", "median", "scc")
                if self.plan.has(n)
            ],
            label="Discounting and SCC",
            sublabel="call: eta_rhos",
            tag="e",
        )
        p.group(
            "recipe",
            "one_of",
            [f"recipe_{r}" for r in RECIPES],
            label="recipe",
            sublabel="call: menu_discs" if self.recipe else why_open,
            default=f"recipe_{self.recipe}" if self.recipe else None,
        )
        p.group(
            "discount_type",
            "one_of",
            [f"dt_{d}" for d in DISCOUNT_TYPES],
            label="discount type",
            sublabel=("call: menu_discs" if self.dtype else why_open) + ". Families K, M, G",
            default=f"dt_{self.dtype}" if self.dtype else None,
        )
        p.group(
            "fit_type",
            "one_of",
            ["fit_ols", "fit_quantreg"],
            label="fit type",
            sublabel="global_parameters.fit_type"
            if self.fit_type
            else f"not selected: fit_type {text(self.gp.get('fit_type'))} is not ols or quantreg",
            default=f"fit_{self.fit_type}" if self.fit_type else None,
        )
        p.group(
            "prep_recipe",
            "one_of",
            ["prep_adding_up", "prep_risk_aversion"],
            label="preprocessing recipe",
            sublabel="not selected: recipe is an argument of reduce_damages, not of run_ssps",
        )

    # ------------------------------------------------------------ checks

    def _checks(self) -> None:
        self._check_call()
        self._check_keys()
        self._check_parameters()
        self._check_camel()
        self._check_masks()
        self._check_files()

    def _check_call(self) -> None:
        c = self.plan.check
        call = self.call
        if call is None:
            c(
                "the call arguments select the run",
                "warn",
                key="menu_discs",
                detail=f"the run YAML alone does not select the run. Recipe, discount type, pulse "
                f"year, eta and rho are arguments of {ENTRY}. Give {Path(self.arg.file).name} "
                f"next to the run file, or --call FILE",
            )
        else:
            unknown = [k for k in call if k not in (*CALL_ARGUMENTS, PRODUCED_KEY)]
            c(
                f"the call file names arguments of {ENTRY} only",
                "warn" if unknown else "ok",
                key=unknown[0] if unknown else None,
                detail=(
                    f"not an argument the note lists: {', '.join(unknown)}. " if unknown else ""
                )
                + f"Arguments: {', '.join(CALL_ARGUMENTS)}",
            )
            for name in ("menu_discs", "eta_rhos", "pulse_years", "sectors"):
                value = call.get(name)
                count = len(value) if isinstance(value, list) else 0
                c(
                    f"call: {name} selects one value",
                    "ok" if count == 1 else "warn",
                    key=name,
                    detail=f"{name} lists {count}. The run loops over the cross product of the "
                    f"lists. The plan draws one run"
                    + ("" if count == 1 else ", so it selects none of them")
                    + " (menu_runs.py:44-45)",
                )
            # USA and AR are required positional arguments (menu_runs.py:23-31).
            absent = [k for k in ("USA", "AR") if k not in call]
            c(
                "call: USA and AR are given",
                status_of(not absent),
                key=absent[0] if absent else "AR",
                detail=(f"missing: {words(absent)}. " if absent else "")
                + f"Both are required positional arguments of {ENTRY}, with no default. "
                "Python TypeError (menu_runs.py:23-31)",
            )
        menu = (call or {}).get("menu_discs")
        pairs = (
            [m for m in menu if isinstance(m, (list, tuple)) and len(m) == 2]
            if isinstance(menu, list)
            else []
        )
        recipes = [str(m[0]) for m in pairs]
        types = [str(m[1]) for m in pairs]
        bad_recipes = [r for r in recipes if r not in RECIPES]
        c(
            "each recipe of menu_discs is adding_up, risk_aversion or equity",
            "unknown" if call is None or not pairs else status_of(not bad_recipes),
            node=f"recipe_{self.recipe}" if self.recipe else None,
            key="menu_discs",
            detail=NOT_READ.replace("Pass --inspect", "Give the call file")
            if call is None
            else (f"{', '.join(bad_recipes)}: " if bad_recipes else "") + "KeyError",
        )
        bad_types = [t for t in types if t not in DISCOUNT_TYPES]
        c(
            "each discount type of menu_discs is one of the eight",
            "unknown" if call is None or not pairs else status_of(not bad_types),
            node=f"dt_{self.dtype}" if self.dtype else None,
            key="menu_discs",
            detail="no call file"
            if call is None
            else "Discount type not implemented. Try one of […]",
        )
        order = (call or {}).get("order")
        c(
            "call: order is scc",
            status_of(order == "scc") if order is not None else "warn",
            key="order",
            detail="the default order is damage_function, not scc. The plan draws the scc order"
            if order is None
            else "the order is not scc: calculate_scc is not drawn"
            if order != "scc"
            else "order scc runs to the SCC",
        )
        if self.eta is not None:
            eta_text = str(self.eta)
            integral = isinstance(self.eta, (int, float)) and float(self.eta).is_integer()
            c(
                f"eta prints as {eta_text} in file names",
                "warn" if integral else "ok",
                node="reduced",
                key="eta_rhos",
                detail="the file name holds str(eta). An eta of 2 and an eta of 2.0 give different "
                "files. The preprocessing run must use the same form (inferred)",
            )

    def _check_keys(self) -> None:
        c = self.plan.check
        r = self.rec
        required = [
            self.results_key,
            "paths.reduced_damages_library",
            self.climate_key,
            "global_parameters",
        ]
        if self.econ_key:
            required.append(self.econ_key)
        if self.formula_sector:
            required.append(f"sectors.{self.formula_sector}.formula")
        undecided = []
        if self.ar is None:
            undecided.append("AR")
        if self.econ_key is None:
            undecided.append("USA")
        if self.sector is None:
            undecided.append("sectors")
        missing = [k for k in required if not r.has(k) and "?" not in k]
        if missing:
            status: Status = "fail"
        else:
            status = "unknown" if undecided else "ok"
        c(
            f"the keys {ENTRY} reads are set",
            status,
            key=missing[0] if missing else None,
            detail=(f"missing: {', '.join(missing)}. " if missing else "")
            + (f"Not settled without the call: {', '.join(undecided)}. " if undecided else "")
            + "Python KeyError",
        )
        if self.sector is not None:
            c(
                f"sector {self.sector} is in the run file",
                status_of(self.formula_sector in self.sectors),
                node="sector_damages",
                key="sectors",
                detail="Python KeyError",
            )
        climate = self.climate
        if self.ar is None:
            c(
                "the climate keys are known to Climate",
                "unknown",
                key="AR",
                detail="AR is not settled",
            )
        else:
            missing_c = [k for k in CLIMATE_REQUIRED if k not in climate]
            injected = [k for k in CLIMATE_INJECTED if k in climate]
            extra = [
                k
                for k in climate
                if k not in (*CLIMATE_REQUIRED, *CLIMATE_OPTIONAL, *CLIMATE_INJECTED)
            ]
            bad = [*missing_c, *injected, *extra]
            c(
                f"{self.climate_key} has the required keys of Climate and no others",
                status_of(not bad),
                node="fair",
                key=f"{self.climate_key}.{bad[0]}" if bad else self.climate_key,
                detail=(f"missing {words(missing_c)}. " if missing_c else "")
                + (f"injected by {ENTRY}: {words(injected)}. " if injected else "")
                + (f"unknown: {words(extra)}. " if extra else "")
                + "TypeError: Climate takes no other keyword (simple_storage.py:47-60, "
                "menu_runs.py:79-83)",
            )
        found = [k for k in INJECTED if k in self.gp]
        c(
            "global_parameters holds no key that run_ssps injects",
            status_of(not found),
            key=f"global_parameters.{found[0]}" if found else "global_parameters",
            detail=f"{found[0] if found else '{k}'} already set in config. Please check "
            f"`global_parameters`.",
        )
        known = [k for k in self.gp if k not in RECIPE_KEYS and k not in INJECTED]
        c(
            "global_parameters holds recipe keys the note lists",
            "warn" if known else "ok",
            key=f"global_parameters.{known[0]}" if known else "global_parameters",
            detail=(f"not listed: {', '.join(known)}. " if known else "")
            + "Unknown keys become attributes silently",
        )
        unused = [k for k in ("scc_quantiles", "extrap_formula") if k in self.gp]
        if unused:
            c(
                "no key that is stored and never used",
                "warn",
                key=f"global_parameters.{unused[0]}",
                detail=f"{', '.join(unused)}: stored and never read in menu or utils "
                "(main_recipe.py:226, 232)",
            )
        subset = self.gp.get("subset_dict")
        c(
            "global_parameters.subset_dict is set",
            status_of(isinstance(subset, dict)),
            node="econ",
            key="global_parameters.subset_dict",
            detail="cut iterates it, so None raises TypeError (simple_storage.py:341-345)",
        )

    def _check_parameters(self) -> None:
        c = self.plan.check
        gp = self.gp
        sector_formula = (
            self.rec.value(f"sectors.{self.formula_sector}.formula")
            if self.formula_sector
            else None
        )
        # The formula must be one of 12 exact strings (main_recipe.py:62-75, 249-251). The
        # plan knows string 6 (main_recipe.py:68). Another formula stays unknown.
        known = isinstance(sector_formula, str) and sector_formula in KNOWN_FORMULAS
        c(
            "the sector formula is one of the 12 exact strings",
            "ok" if known else "unknown",
            node="fit",
            key=f"sectors.{self.formula_sector}.formula" if self.formula_sector else "sectors",
            detail="Formula not implemented. Try one of […] (main_recipe.py:249-251). "
            + (
                "It is string 6 of the 12 (main_recipe.py:68)"
                if known
                else "The plan knows string 6 of the 12 (main_recipe.py:68). The other 11 are "
                "not in the notes"
            )
            + (f". Configured: {text(sector_formula)}" if isinstance(sector_formula, str) else ""),
        )
        fit_type = gp.get("fit_type", "ols")
        c(
            "fit_type is ols or quantreg",
            status_of(fit_type in FIT_TYPES),
            node="fit",
            key="global_parameters.fit_type",
            detail=(f"{text(fit_type)}" if fit_type not in FIT_TYPES else "{type}")
            + " is not valid option! (at fit time)",
        )
        # The length check runs under every fit type. Both defaults hold 19 values
        # (main_recipe.py:144-165, 240-243).
        lengths = [_length(gp.get(k)) for k in ("quantreg_quantiles", "quantreg_weights")]
        status: Status = "unknown" if None in lengths else status_of(lengths[0] == lengths[1])
        c(
            "quantreg quantiles and weights have equal lengths",
            status,
            node="fit",
            key="global_parameters.quantreg_weights"
            if "quantreg_weights" in gp
            else "global_parameters.quantreg_quantiles",
            detail="Length of quantreg quantiles does not match length of weights. "
            + f"Quantiles {'?' if lengths[0] is None else lengths[0]}, weights "
            + f"{'?' if lengths[1] is None else lengths[1]}, 19 each by default. The check runs "
            "under every fit type (main_recipe.py:144-165, 240-243)",
        )
        self._check_clip_gmsl(sector_formula)
        bad = [a for a in self.fa if a not in FAIR_AGGREGATIONS]
        c(
            "each fair_aggregation is ce, mean, gwr_mean, median or median_params",
            status_of(not bad and isinstance(gp.get("fair_aggregation", []), list)),
            node="md",
            key="global_parameters.fair_aggregation",
            detail=f"{bad[0] if bad else '{agg}'} is not available…",
        )
        # With an empty list the tool does not raise. calculate_scc and
        # stream_discount_factors are skipped, so no scc and no marginal_damages are written.
        # The uncollapsed outputs still run for every type under ols (main_recipe.py:327-336).
        c(
            "fair_aggregation is not empty",
            "ok" if self.fa else "warn",
            node="md",
            key="global_parameters.fair_aggregation",
            detail="with an empty list the run writes no scc and no marginal_damages. It does "
            "not raise. The uncollapsed outputs still run (main_recipe.py:327-336)",
        )
        # The default fair_dims_list is [["simulation"]] (menu_runs.py:38-39).
        dims = (self.call or {}).get("fair_dims_list")
        if "median_params" not in self.fa or (dims is None and self.call is not None):
            status = "ok"
        elif dims is None:
            status = "unknown"
        else:
            beyond = [
                d
                for item in dims
                for d in (item if isinstance(item, list) else [item])
                if d != "simulation"
            ]
            status = "warn" if beyond else "ok"
        c(
            "median_params with fair_dims of simulation only",
            status,
            node="md",
            key="fair_dims_list",
            detail="the docstring forbids more fair_dims, the code averages over them"
            + (
                ". fair_dims_list is not in the call file. Its default is [[simulation]] "
                "(menu_runs.py:38-39)"
                if dims is None and "median_params" in self.fa
                else ""
            ),
        )
        method = gp.get("ext_method", "global_c_ratio")
        c(
            "ext_method is global_c_ratio",
            status_of(method == "global_c_ratio"),
            node="fit",
            key="global_parameters.ext_method",
            detail="the only method of the fit's extrapolation of the coefficients after "
            "ext_subset_end_year. Any other value leaves parameters unbound: Python "
            "UnboundLocalError (wording inferred) (utils.py:420-440, 452)",
        )
        suffix = gp.get("filename_suffix", "")
        c(
            "another run can overwrite these files",
            "warn" if not suffix else "unknown",
            node="scc" if self.runs_scc else "md",
            key="global_parameters.filename_suffix",
            detail="file names omit formula, fit_type, weitzman_parameter, fair_aggregation and "
            "discrete_discounting. Runs that differ only in these overwrite each other"
            + (
                " unless filename_suffix is set"
                if not suffix
                else ". Compare filename_suffix across runs"
            ),
        )
        self._check_subset_keys()
        if self.recipe is not None and self.fit_type == "quantreg":
            c(
                "risk_aversion and equity are not combined with quantreg",
                "warn" if self.recipe in ("risk_aversion", "equity") else "ok",
                node="fit_quantreg",
                key="global_parameters.fit_type",
                detail="quantreg needs adding_up preprocessed with quantreg (inferred). "
                "Preprocessing: Quantile regression is not compatible with risk aversion…",
            )
        c(
            "reduce_damages is not called with adding_up and an eta",
            "unknown",
            node="prep_adding_up",
            key="paths.reduced_damages_library",
            detail="an argument of reduce_damages, not in the run file or the call file. "
            "Message: Adding up does not take an eta argument. Please set to None.",
        )

    def _check_clip_gmsl(self, formula: Any) -> None:
        """clip_gmsl needs one of two formulas, compared by their terms (main_recipe.py:265-269)."""
        clip = self.gp.get("clip_gmsl", False)
        terms = _terms(formula) if isinstance(formula, str) else None
        if clip is False:
            status: Status = "ok"
        elif terms is None:
            status = "unknown"
        else:
            status = status_of(terms in CLIP_GMSL_TERMS)
        c = self.plan.check
        c(
            "clip_gmsl comes with the formula it needs",
            status,
            node="fit",
            key="global_parameters.clip_gmsl",
            detail="bare AssertionError. clip_gmsl needs -1 + anomaly + anomaly² + gmsl + gmsl² "
            "or -1 + gmsl + gmsl² (main_recipe.py:265-269). Compared by terms"
            + ("" if clip is False or terms is not None else ". The formula is not settled"),
        )

    def _check_subset_keys(self) -> None:
        """A subset_dict key that is not a coordinate is ignored silently (simple_storage.py)."""
        subset = self.gp.get("subset_dict")
        if not isinstance(subset, dict):
            return
        odd = [str(k) for k in subset if k not in ECON_COORDINATES]
        self.plan.check(
            "subset_dict names coordinates of the econ data",
            "warn" if odd else "ok",
            node="econ",
            key=f"global_parameters.subset_dict.{odd[0]}"
            if odd
            else "global_parameters.subset_dict",
            detail=(f"not a coordinate the plan knows: {words(odd)}. " if odd else "")
            + "A key that is not a coordinate is ignored silently, so a misspelling cuts nothing "
            f"(simple_storage.py:341-345). Coordinates: {words(ECON_COORDINATES)}",
        )

    def _check_camel(self) -> None:
        """A CAMEL sector reads its damage function from a library (menu_runs.py:101-113)."""
        called = (self.call or {}).get("sectors")
        names = [str(x) for x in called] if isinstance(called, list) else list(self.sectors)
        camel = [n for n in names if "CAMEL" in n]
        if not camel:
            return
        has = self.rec.has("paths.ssp_damage_function_library")
        self.plan.check(
            "a CAMEL sector has paths.ssp_damage_function_library",
            status_of(has),
            node="fit",
            key="paths.ssp_damage_function_library",
            detail=f"{words(camel)}: a sector whose name holds CAMEL reads its damage function "
            "from paths.ssp_damage_function_library and overrides save_files. Without the key "
            "the run stops: Python KeyError (wording inferred) (menu_runs.py:101-113)",
        )

    def _check_masks(self) -> None:
        """Masks without ecs_mask_path mask nothing (simple_storage.py:175, menu_runs.py:50-51)."""
        masks = (self.call or {}).get("masks")
        named = [m for m in masks if isinstance(m, str)] if isinstance(masks, list) else []
        if not named or self.ar is None:
            return
        has = "ecs_mask_path" in self.climate
        self.plan.check(
            f"masks come with {self.climate_key}.ecs_mask_path",
            "ok" if has else "warn",
            node="fair",
            key="masks",
            detail=f"masks {words(named)}. "
            + (
                ""
                if has
                else "ecs_mask_path is absent: nothing is masked, yet the outputs go to "
                "the mask's folder. "
            )
            + "(simple_storage.py:175, menu_runs.py:50-51)",
        )

    def _check_files(self) -> None:
        c = self.plan.check
        lib = self.rec.value("paths.reduced_damages_library")
        if self.recipe is None or self.sector is None:
            files: list[str] = []
        elif self.recipe == "adding_up":
            files = [f"adding_up_{red}.zarr" for red in ("cc", "no_cc")]
        else:
            files = [f"risk_aversion_{red}_eta{self.eta}.zarr" for red in ("cc", "no_cc")]
        label = "the reduced damage files of the recipe exist"
        message = (
            "Adding up reduced damages not found: … Please reduce damages for for `adding_up`."
            if self.recipe == "adding_up"
            else "Risk-aversion CEs not found. Please run CE_calculation.ipynb for `risk_aversion`."
        )
        node = f"recipe_{self.recipe}" if self.recipe else "reduced"
        if not files or (self.recipe != "adding_up" and self.eta is None):
            c(
                label,
                "unknown",
                node=node,
                key="paths.reduced_damages_library",
                detail="recipe, sector or eta is not selected",
            )
        elif not self.inspect:
            c(label, "unknown", node=node, key="paths.reduced_damages_library", detail=NOT_READ)
        else:
            folder = Path(lib) / str(self.sector) if isinstance(lib, str) else None
            if folder is None or not folder.is_absolute():
                c(
                    label,
                    "unknown",
                    node=node,
                    key="paths.reduced_damages_library",
                    detail="a relative or missing path. dscim passes it to open and xarray as "
                    "it is, so it resolves against the working directory of the run, which the "
                    "plan does not know (menu_runs.py:87)",
                )
            elif not folder.parent.is_dir():
                c(
                    label,
                    "unknown",
                    node=node,
                    key="paths.reduced_damages_library",
                    detail=f"{folder.parent} is not reachable from here",
                )
            else:
                missing = [f for f in files if not (folder / f).exists()]
                c(
                    label,
                    status_of(not missing),
                    node=node,
                    key="paths.reduced_damages_library",
                    detail=(f"missing {words(missing)} in {folder}. " if missing else "") + message,
                )
        self._check_chunks()
        self._check_fair_labels()

    def _open(self, key: str) -> tuple[Any, str]:
        """Open a reachable file through okasa.data. Return the reference, or None and why."""
        value = self.rec.value(key)
        if not isinstance(value, str):
            return None, f"{key} is not set"
        target = Path(value)
        if not target.is_absolute():
            return None, (
                f"{key} is a relative path. dscim resolves it against the working directory of "
                f"the run, which the plan does not know (simple_storage.py:89, 109)"
            )
        if not target.exists():
            return None, f"{value} is not reachable from here"
        try:
            from okasa.data import open as open_data
        except ImportError as error:
            return None, f"reading file metadata: {error}"
        try:
            return open_data(target), ""
        except Exception as error:  # an unreadable header is an unknown, not a crash
            return None, f"{target.name} could not be read: {error}"

    def _check_chunks(self) -> None:
        c = self.plan.check
        label = "the batch chunk of the sector damages is 15"
        key = f"{self.sector_key}.sector_path"
        detail = "'batch' dim on damages does not have chunksize of 15. Please rechunk."
        if not self.inspect:
            c(label, "unknown", node="sector_damages", key=key, detail=NOT_READ)
            return
        ref, why = self._open(key) if self.sector else (None, "the sector is not selected")
        if ref is None:
            c(label, "unknown", node="sector_damages", key=key, detail=why)
            return
        chunks: list[int] = []
        try:
            dataset = ref.dataset
            for name in dataset.data_vars:
                var = dataset[name]
                if "batch" in var.dims and var.chunks is not None:
                    chunks.append(int(var.chunks[var.dims.index("batch")][0]))
        except Exception as error:  # metadata that cannot be read is an unknown
            c(
                label,
                "unknown",
                node="sector_damages",
                key=key,
                detail=f"chunks could not be read: {error}",
            )
            return
        if not chunks:
            c(
                label,
                "unknown",
                node="sector_damages",
                key=key,
                detail="no chunked variable has batch",
            )
            return
        c(
            label,
            status_of(all(size == 15 for size in chunks)),
            node="sector_damages",
            key=key,
            detail=f"batch chunks {sorted(set(chunks))}. Message otherwise: {detail}"
            if all(size == 15 for size in chunks)
            else detail,
        )

    def _check_fair_labels(self) -> None:
        c = self.plan.check
        label = "the FaIR file has the pulse year, the gases and the scenarios"
        key = f"{self.climate_key}.gmst_fair_path"
        if not self.inspect:
            c(label, "unknown", node="fair", key=key, detail=NOT_READ)
            return
        ref, why = self._open(key) if self.ar is not None else (None, "AR is not settled")
        if ref is None:
            c(label, "unknown", node="fair", key=key, detail=why)
            return
        try:
            indexes = ref.dataset.indexes
            have = {
                name: {str(v) for v in indexes[name]}
                for name in ("pulse_year", "gas", "rcp")
                if name in indexes
            }
        except Exception as error:  # labels that cannot be read are an unknown
            c(label, "unknown", node="fair", key=key, detail=f"labels could not be read: {error}")
            return
        wanted = {
            "pulse_year": [str(self.pulse)] if self.pulse is not None else [],
            "gas": self.gases or [],
            "rcp": self.scenarios or [],
        }
        missing = [
            f"{name} {value}"
            for name, values in wanted.items()
            for value in values
            if name in have and value not in have[name]
        ]
        absent = [name for name, values in wanted.items() if values and name not in have]
        if absent and not missing:
            c(
                label,
                "unknown",
                node="fair",
                key=key,
                detail=f"the file has no coordinate {words(absent)}",
            )
            return
        c(
            label,
            status_of(not missing),
            node="fair",
            key=key,
            detail=(f"missing: {', '.join(missing)}. " if missing else "")
            + "xarray KeyError (inferred)",
        )


def _length(value: Any) -> int | None:
    """Length of a quantreg list, 19 when the key is absent, None when it is no list."""
    if value is None:
        return QUANTREG_DEFAULT
    return len(value) if isinstance(value, list) else None


_SQUARE = (
    re.compile(r"np\.power\((\w+),2\)"),
    re.compile(r"I\((\w+)\*\*2\)"),
    re.compile(r"(\w+)\*\*2"),
)


def _terms(formula: str) -> frozenset[str] | None:
    """The terms of a formula right of ``~``, with squares written x^2, or None."""
    if "~" not in formula:
        return None
    terms = set()
    for part in formula.split("~", 1)[1].split("+"):
        term = part.replace(" ", "")
        for pattern in _SQUARE:
            term = pattern.sub(r"\1^2", term)
        terms.add(term)
    return frozenset(terms)


def _upv_cases() -> list[dict[str, str]]:
    """The uncollapsed present value by discount type (main_recipe.py:1103-1117, 1268-1334)."""
    md = "\\mathrm{MD}^{\\mathrm{unc}}_{t,\\ldots}"
    return [
        {
            "value": f"\\sum_{{t \\ge t_0}} (1 + k)^{{-(t - t_0)}} {md}",
            "when": "constant types, discrete_discounting true",
        },
        {
            "value": f"\\sum_{{t \\ge t_0}} \\exp(-k (t - t_0)) {md}",
            "when": "constant types, discrete_discounting false",
        },
        {
            "value": f"\\sum_{{t \\ge t_0}} \\delta(c^{{\\mathrm{{nc}}}})_t {md}",
            "when": "naive_ramsey, naive_gwr",
        },
        {
            "value": f"\\sum_{{t \\ge t_0}} \\operatorname{{mean}}_{{s,m}} "
            f"\\delta(c^{{\\mathrm{{nr}}}})_t {md}",
            "when": "gwr_gwr",
        },
        {
            "value": f"\\sum_{{t \\ge t_0}} \\delta(C^{{\\mathrm{{ctl}}}} \\,/\\, P)_t {md}",
            "when": "euler types, aggregation uncollapsed",
        },
    ]


def _gc_cases() -> list[dict[str, str]]:
    """Global consumption by recipe and family (note 2.9, the table of nine cells)."""
    y = "\\sum_r Y"
    ce_l = "\\operatorname{CE}^{L}_r(y)"
    return [
        {"value": y, "when": "adding_up or risk_aversion, family K"},
        {"value": f"\\operatorname{{mean}}_m {y}", "when": "adding_up or risk_aversion, family M"},
        {"value": f"\\operatorname{{mean}}_{{s,m}} {y}", "when": "adding_up, family G"},
        {
            "value": "\\sum_r \\operatorname{CE}_{s,m}(y) \\operatorname{mean}_{s,m} L",
            "when": "risk_aversion, family G",
        },
        {"value": f"{ce_l} \\sum_r L", "when": "equity, family K"},
        {"value": f"\\operatorname{{mean}}_m ({ce_l} \\sum_r L)", "when": "equity, family M"},
        {
            "value": f"\\operatorname{{CE}}_{{s,m}}({ce_l}) \\sum_r \\operatorname{{mean}}_{{s,m}} "
            f"L",
            "when": "equity, family G",
        },
    ]
