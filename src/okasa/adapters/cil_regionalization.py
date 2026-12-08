"""Adapter for the Monte Carlo pipeline TOML of cil_regionalization.
This module is internal.

The flow, the defaults, the rules, the checks and the message texts follow
ClimateImpactLab/cil_regionalization, re-read at 70c4ab5 (library main, round 8).
Every citation names a file and a line at that commit. The tool is never imported or run.
Where nothing says, the plan says "not stated". What the adapter cannot state correctly
is a gap of the plan, never a wrong order.
"""

from __future__ import annotations

import csv
import io
import itertools
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from okasa.adapters import Adapter, AdapterResult, ConfigFile, SourceFile, register_adapter
from okasa.adapters._config import (
    NOT_READ,
    AdapterError,
    Plan,
    Recorder,
    file_info,
    list_values,
    local,
    parse_toml,
    parse_yaml,
    read_bool,
    read_small_json,
    read_small_text,
    sha256,
    status_of,
    synthetic,
    text,
    toml_lines,
    yaml_lines,
)
from okasa.flow import Flow
from okasa.semantics.model import Status
from okasa.spec.io import from_dict
from okasa.spec.models import FlowSpec

__all__ = ["CilRegionalization"]

#: The detail of a pydantic error. The wording comes from pydantic >= 2.6
#: (pyproject.toml:22 at 70c4ab5) and is not quoted.
PYDANTIC = "pydantic validation error (pydantic >= 2.6, pyproject.toml:22)"
#: A message that the code holds at the cited lines and the plan does not quote.
RAISES = "Raises. The message is in the code at the lines cited"

FOLLOWS = "cil_regionalization@70c4ab5"
REPOSITORY = "ClimateImpactLab/cil_regionalization"
COMMIT = "70c4ab5577878ffe2df7a7d3d191c8a35e5e8503"
#: Paths of the library, from its root. ``mc`` is the Monte Carlo pipeline module.
MC = "cil_regionalization/pipelines/montecarlo.py"

#: Keys the library refuses by name, with the key that replaces them (montecarlo.py:275-285).
REFUSED_KEYS = {"data.factor_cols": '[[step]] op = "multiply", by = <join>, at = "source"'}

#: Keys of each strict section of the pipeline TOML (note 1.2). Unknown keys raise.

SECTIONS: dict[str, frozenset[str]] = {
    "": frozenset(
        {"weights", "tree", "data", "policies", "stats", "output", "run", "reduce", "join", "step"}
    ),
    "weights": frozenset({"dir", "stem", "weight"}),
    "tree": frozenset({"root", "levels", "filename", "subtract_filename", "expect", "exclude"}),
    "data": frozenset(
        {
            "format",
            "value_col",
            "denominator_col",
            "kind",
            "version",
            "group_col",
            "region_dim",
            "region_labels",
            "region_col",
        }
    ),
    "policies": frozenset({"on_unmatched", "on_zero_weight", "on_absent_from_data"}),
    "stats": frozenset(
        {
            "sample_dims",
            "time_col",
            "windows",
            "quantiles",
            "include_mean",
            "include_n_members",
            "quantile_method",
            "summation",
            "time_reduction",
            "years",
            "model_weights",
            "model_weight_level",
            "model_weight_names",
            "model_dims",
            "warming_levels",
        }
    ),
    "stats.warming_levels": frozenset(
        {
            "gmst",
            "member",
            "time_col",
            "value_col",
            "sep",
            "reference_period",
            "offset",
            "levels",
            "half_width",
            "smoothing",
            "join",
            "periods",
        }
    ),
    "output": frozenset({"dir", "write_leaves", "leaves_stem", "stem", "write_reduced"}),
    "run": frozenset({"n_workers"}),
    "reduce": frozenset({"kind", "pandas"}),
    "reduce.pandas": frozenset({"memory_gb", "targets_per_block", "n_workers"}),
}

#: Required keys of the pipeline TOML (note 1.2). Weights keys only with [weights].
REQUIRED = (
    "tree.root",
    "tree.levels",
    "tree.filename",
    "tree.expect",
    "data.kind",
    "data.version",
    "stats.sample_dims",
    "stats.time_col",
    "output.dir",
)
WEIGHTS_REQUIRED = ("weights.dir", "weights.weight")
WARMING_REQUIRED = (
    "gmst",
    "member",
    "reference_period",
    "offset",
    "levels",
    "half_width",
    "smoothing",
    "join",
    "periods",
)

KINDS = ("extensive", "intensive", "ratio")
#: The normalization each kind needs (note 1.6).
#: Function groups, as the stage names of the code.
G_INGEST = {"group": "1.0", "group_title": "Ingest"}
G_AGGREGATE = {"group": "2.0", "group_title": "Aggregate"}
G_STATISTICS = {"group": "3.0", "group_title": "Statistics"}

#: A ratio of two sums is not a plain sum, and its symbol says so.
RATIO_SYMBOL = "\\sum_r N/\\sum_r D"
NEEDS = {"extensive": "per_source", "intensive": "per_destination", "ratio": "per_source"}
#: Node id of each kind. ``apply`` is the extensive kind, as in the example spec.
MEMBER = {"extensive": "apply", "intensive": "apply_intensive", "ratio": "apply_ratio"}
FORMATS = ("parquet", "csv", "netcdf")
QUANTILE_METHODS = ("linear", "lower_step", "inverted_cdf")
SUMMATIONS = ("fast", "exact")
TIME_REDUCTIONS = ("window_mean", "pooled", "per_year")
POLICY_VALUES = ("error", "skip")

#: Dimension names of the plan. Identity is the name.
SOURCE, TARGET, WINDOW, STAT, LEVEL = "hierid", "target", "window", "statistic", "warming_level"
#: Semantic role of the production tree levels: draws and models are an ensemble. This is okasa's
#: reading. The guide names the batch, the RCP, the climate model and the socioeconomic scenario
#: as levels (docs/guide/pipeline.md:3-5). It does not name iam.
TREE_ROLES = {
    "batch": "ensemble",
    "gcm": "ensemble",
    "rcp": "scenario",
    "ssp": "scenario",
    "iam": "scenario",
}
#: Index letters of the note (section 1.10) for tree levels.
LEVEL_LETTERS = {"batch": "b", "gcm": "g", "rcp": "p", "iam": "i", "ssp": "s"}
#: Letters the note gives to something else: the member, the output, a window index, a level.
_TAKEN_LETTERS = frozenset("rtawqlmzhk")
_NAME_OK = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

#: Most leaves the plan counts. Beyond it the count is unknown.
LEAF_LIMIT = 1_000_000

#: Output columns a tree level may not be named after (montecarlo.py:2772-2795). The 11 fixed
#: names, besides the id fields of the weights artifact. ``weight_share`` is SHARE_COLUMN
#: (apply.py:63) and ``target_ordinal`` is ORDINAL_COLUMN (leaves.py:37).
OUTPUT_COLUMNS = (
    "window",
    "statistic",
    "plain_median",
    "n_members",
    "n_models",
    "n_sample",
    "warming_level",
    "n_bin_members",
    "weight_share",
    "model_weight",
    "target_ordinal",
)

#: The share of the weight basis is a column that travels with the values. The weights step
#: writes it on each row (apply.py:699-704), the rows and the leaf file keep it
#: (montecarlo.py:3204-3206), and each reduction keeps the smallest share of what it reduced.
SHARE_COLUMN = "weight_share"
#: The share on a row, and the share of a statistic.
SHARE_ROW_SYMBOL = "\\sigma"
SHARE_SYMBOL = "\\phi"
SHARE_LABEL = "share of the weight basis behind the value of the row"
SHARE_MEANS_LABEL = (
    "share of the weight basis. The smallest over the years of the window that have a value"
)
SHARE_STATISTIC_LABEL = (
    "share of the weight basis. The smallest over the members behind the statistic"
)
SHARE_NOTE = (
    "Writes the column weight_share on the same rows as the value: 1 where every source row of "
    "the target that carries basis contributed, else the basis of the sources that contributed "
    "over the whole basis of the target (apply.py:699-704). The rows keep it"
)
SHARE_NOTE_LEAF = ", and so does the leaf file (montecarlo.py:3204-3206)."
SHARE_WINDOW_NOTE = (
    "The share keeps its smallest value over the years of the window that have a value, and is "
    "NaN where no year has one (stats.py:1183-1197)."
)
#: The refusals of a warming-levels run on its spans.
WHOLE_SPANS = (
    "A leaf with no row for a year of a span is refused (montecarlo.py:2318-2321, 2395-2408). A "
    "group with no value in a year of a span is refused too, a NaN included "
    "(pandas_blocks.py:899-926, 1059-1060)."
)

#: The weights manifest must record these (note 1.4).
MANIFEST_ROLES = ("id_fields", "source_key_columns", "weight_names")


#: Plain meanings of the production tree levels. The guide names the batch, the RCP, the climate
#: model and the socioeconomic scenario (docs/guide/pipeline.md:3-5, montecarlo.py:448-453,
#: examples/aggregation/README.md:5-6). ``iam`` is okasa's reading of the name.
MEANINGS = {
    "batch": "batch of Monte Carlo draws",
    "gcm": "climate model",
    "rcp": "emissions scenario (RCP)",
    "iam": "economic model",
    "ssp": "socioeconomic scenario (SSP)",
}
#: Levels whose meaning is okasa's reading and not the library's.
READ_BY_OKASA = ("iam",)

#: The stages of ``cilreg pipeline --stage``. It is a command-line argument and not a config
#: key (montecarlo.py:3352-3359).
STAGES = ("all", "aggregate", "reduce")
#: Keys of the side file ``<config stem>.call.yaml``.
CALL_KEYS = frozenset({"stage", "produced_by"})
#: Nodes whose producers a side file may declare.
PRODUCED_NODES = ("tree", "hist", "leaves")
PRODUCER_KEYS = frozenset({"title", "source", "by", "note"})
#: Words in the title of a producer that say the step is a clamp, which does not commute.
CLAMP_WORDS = ("clamp", "clip", "winsor", "censor")


@dataclass(frozen=True)
class Op:
    """What okasa says of one operation of the library (the library's op names, cil-gap.md item 1).

    Attributes
    ----------
    concept
        The concept of the vocabulary that draws the step.
    commutes
        ``yes``, ``no`` or ``when`` the conditions hold: whether the step commutes with a
        weighted sum over another axis.
    conditions
        Ids of the vocabulary conditions of ``when``.
    cite
        Where the library does it, at 70c4ab5.
    drawn
        False when the operation is stated in the notes of a node and never drawn as a step.
        An op name is never reused with a new meaning.
    why
        For an operation that is not drawn, the reason.
    """

    concept: str
    commutes: str
    conditions: tuple[str, ...]
    cite: str
    drawn: bool = True
    why: str = ""


#: The op table. Each entry is okasa's own declaration (concept, commutation, conditions),
#: with the place the library does the step. ``pooled_statistics`` is one function of the
#: library and two siblings of the plan, ``mean`` and ``quantiles`` (stats.py:1484, 528-687).
OPS: dict[str, Op] = {
    # Not drawn: it reads the leaf that the tree step already holds (the notes of the tree step).
    "read_leaf": Op(
        "table",
        "yes",
        (),
        "montecarlo.py:2961-2974, 3133",
        drawn=False,
        why="it is the read of the tree node, stated in its notes",
    ),
    "subtract": Op("difference", "when", ("same-missing",), "montecarlo.py:3016-3075, 3134-3142"),
    # A sum that skips NaN with min_count=1 (apply.py:684, 690, 696). So the sum of W (V - V_hist)
    # differs from the difference of the sums when the two files miss different cells.
    "apply_weights:extensive": Op("contract", "when", ("same-missing",), "apply.py:8-13, 675-698"),
    "apply_weights:intensive": Op("contract", "when", ("same-missing",), "apply.py:8-13, 675-698"),
    "apply_weights:ratio": Op(
        "contract", "no", (), "apply.py:8-13, 670, 678-682, 698, 707-710, 724-725"
    ),
    "window_mean": Op(
        "resample", "when", ("same-missing",), "stats.py:13-15, 1243-1384; montecarlo.py:3263-3272"
    ),
    "label_years": Op("resample", "yes", (), "pandas_blocks.py:791-821"),
    "keep_years": Op("select", "yes", (), "pandas_blocks.py:838-851"),
    "attach_model_weight": Op(
        "join",
        "yes",
        (),
        "montecarlo.py:3288-3293, 2329-2333",
        drawn=False,
        why="the weight is looked up in the parent. It is attached per leaf in the worker under "
        "stage all with window_mean (montecarlo.py:3288-3293), and per block when the run goes "
        "by blocks (pandas_blocks.py:1114-1115). The plan draws the file as the input smme of "
        "the mean and the quantiles",
    ),
    "mean": Op("mean", "when", ("same-missing", "same-members"), "stats.py:528-687, 1484"),
    "quantiles": Op("quantiles", "no", (), "stats.py:528-687, 1484"),
    "check_quantile_order": Op(
        "validate",
        "yes",
        (),
        "stats.py:916-978, 1506-1513",
        drawn=False,
        why="it refuses crossing quantiles and changes no value. The plan states it as a note "
        "of the stack step, which it runs after, or of the quantiles step when there is no stack",
    ),
    "weight_share": Op(
        "statistic", "unknown", (), "stats.py:1146-1169, 1183-1197, 1497-1502; apply.py:699-704"
    ),
}


def quantile_label(q: float) -> str:
    """The label the library writes for a quantile: q05, q50, q2.5, and q7 for 0.07.

    The rule is the library's (stats.py:1069-1073): ``percent = 100.0 * q``, then two digits
    when ``percent`` is a whole number, else ``%g``. No rounding comes first, so 0.07 gives
    ``q7`` and 0.05 gives ``q05``.
    """
    percent = 100.0 * q
    if percent == int(percent):
        return f"q{int(percent):02d}"
    return f"q{percent:g}"


def call_file_for(path: Path) -> Path:
    """The side file of an adapter call next to a config: ``<config stem>.call.yaml``."""
    return path.with_name(f"{path.stem}.call.yaml")


def _read_call(
    path: Path, call: Path | None
) -> tuple[ConfigFile | None, dict[str, Any], dict[str, int], str]:
    """Read the side file when it exists or is named. Unknown keys and bad values raise."""
    target = call if call is not None else call_file_for(path)
    if call is None and not target.exists():
        return None, {}, {}, str(target)
    raw, body = file_info(target)
    data = parse_yaml(body, str(target))
    info = ConfigFile(str(target), sha256(raw), "yaml")
    unknown = sorted(set(data) - CALL_KEYS)
    if unknown:
        raise AdapterError(
            f"call file {target} has the keys {', '.join(unknown)}. The call file of "
            f"cil_regionalization holds {', '.join(sorted(CALL_KEYS))}"
        )
    stage = data.get("stage", "all")
    if stage not in STAGES:
        raise AdapterError(
            f"call file {target}: stage {text(stage)} is not one of {', '.join(STAGES)} "
            f"(cilreg pipeline --stage, montecarlo.py:3352-3359)"
        )
    produced = data.get("produced_by") or {}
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
    return info, data, yaml_lines(body), str(target)


def _strings(value: Any) -> list[str] | None:
    """A list of strings, or None when the value is not one."""
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return list(value)
    return None


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _section(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name)
    return value if isinstance(value, dict) else {}


@register_adapter("cil_regionalization")
class CilRegionalization(Adapter):
    """Monte Carlo pipeline TOML of cil_regionalization (cilreg pipeline)."""

    suffixes = (".toml",)
    sections = ("tree", "stats")
    follows = FOLLOWS
    calls = True
    documents = "okasa.adapters.cil_documents:read_document"

    @classmethod
    def claims(cls, data: Mapping[str, Any]) -> bool:
        """True for a document of the library, or a manifest written before the contract."""
        from okasa.adapters.cil_documents import claims

        return claims(data)

    def read(self, path: Path, *, inspect: bool = False, call: Path | None = None) -> AdapterResult:
        """Read a pipeline TOML and return the plan with its checks.

        Parameters
        ----------
        path
            The pipeline TOML.
        inspect
            Read the weights manifest, the SMME and GMST tables and a leaf
            header when they are reachable, and test that the leaves exist.
        call
            The side file of what the config cannot hold: the stage of ``cilreg pipeline
            --stage`` and the steps that made the tree before the tool. By
            default ``<config stem>.call.yaml`` next to the config, when it exists.
        """
        raw, body = file_info(path)
        data = parse_toml(body, str(path))
        _refuse_weights_toml(data, str(path))
        _refuse_combine_toml(data, str(path))
        info, call_data, call_lines, call_file = _read_call(path, call)
        cil = _Cil(str(path), path, data, body, inspect, call_data, call_file, call_lines)
        plan = cil.build()
        return AdapterResult(
            flow=plan[0],
            checks=plan[1],
            config=ConfigFile(str(path), sha256(raw), "toml"),
            adapter="cil_regionalization",
            follows=FOLLOWS,
            call=info,
            files=cil.files(),
            dim_values=cil.dim_values(),
        )


def _refuse_weights_toml(data: dict[str, Any], path: str) -> None:
    """A weights TOML of ``cilreg run`` (note 1.3) is another schema. Refuse it by name."""
    marks = [
        k for k in ("project", "regions", "grid", "source", "backend", "validation") if k in data
    ]
    if marks and not {"tree", "stats"} & set(data):
        raise AdapterError(
            f"config {path} is a weights TOML of 'cilreg run' (schema Config, with "
            f"{', '.join('[' + m + ']' for m in marks)}). The cil_regionalization adapter reads "
            f"the pipeline TOML of 'cilreg pipeline' (MonteCarloPipelineConfig), with [tree], "
            f"[data], [stats] and [output]"
        )


def _refuse_combine_toml(data: dict[str, Any], path: str) -> None:
    """A TOML with a ``[combine]`` table is a combine run, which has its own schema. Refuse it.

    ``cilreg pipeline`` runs it by another path, and the config holds the runs to combine and
    no tree (montecarlo.py:3368-3372, pipelines/combine.py:757-760). The plan would show a tree
    that the run does not have.
    """
    if "combine" in data:
        raise AdapterError(
            f"config {path} is a combine config of 'cilreg pipeline' (a [combine] table, with "
            f"[[combine.input]]). 'cilreg pipeline' runs it by the combine path, with a schema "
            f"of its own (montecarlo.py:3368-3372, pipelines/combine.py:757-760). The "
            f"cil_regionalization adapter reads the pipeline TOML with [tree], [data], [stats] "
            f"and [output]. It does "
            f"not model a combine run"
        )


class _Cil:
    """Derive the plan of one pipeline TOML."""

    def __init__(
        self,
        file: str,
        path: Path,
        data: dict[str, Any],
        body: str,
        inspect: bool,
        call: dict[str, Any] | None = None,
        call_file: str = "",
        call_lines: dict[str, int] | None = None,
    ):
        self.file = file
        self.base = path.parent
        self.data = data
        self.body = body
        self.inspect = inspect
        self.call = call or {}
        self.arg = Recorder(call_file, self.call, call_lines or {}, argument=True)
        self.rec = Recorder(file, data, toml_lines(body))
        self.plan = Plan()
        self.gaps: list[dict[str, Any]] = []
        self.has_weights = "weights" in data
        self.weights = _section(data, "weights")
        self.tree = _section(data, "tree")
        self.dat = _section(data, "data")
        self.stats = _section(data, "stats")
        self.output = _section(data, "output")
        self.warming = (
            self.stats["warming_levels"]
            if isinstance(self.stats.get("warming_levels"), dict)
            else None
        )
        self.kind = self.dat.get("kind") if self.dat.get("kind") in KINDS else None
        self.format = self.dat.get("format", "parquet")
        self.time = self._time_name()
        self.levels = self._levels()
        self.expect = self._expect()
        self.leaves = self._leaf_combos()
        self.windows = self._windows()
        self.quantiles = self._quantiles()
        self.include_mean = read_bool(self.stats.get("include_mean"))
        self.sample = _strings(self.stats.get("sample_dims")) or []
        self.manifest: dict[str, Any] | None = None
        self.manifest_reason = NOT_READ
        self.stage: str = self.call.get("stage", "all")
        self.producers = self._producers()
        #: A ``[[join]]`` or a ``[[step]]`` changes the values before the weights. The plan does
        #: not draw them (a gap), so the commutation of the weights step is unknown. A join that
        #: only feeds ``data.denominator_col`` is drawn, as a table that feeds D.
        self.joined = "step" in data or ("join" in data and self.denominator_join() is None)
        # Step numbers. A group of steps before the tool shifts the others by one.
        self.before = any(
            self.producers.get(node) for node in ("tree", "hist") if self.stage != "reduce"
        )
        self.g_before = {"group": "1.0", "group_title": "Before the tool"}
        shift = 1 if self.before else 0
        self.g_ingest = {"group": f"{1 + shift}.0", "group_title": "Ingest"}
        self.g_aggregate = {"group": f"{2 + shift}.0", "group_title": "Aggregate"}
        # Stage reduce has no aggregate group: the leaf files are its input.
        last = 2 if self.stage == "reduce" else 3
        self.g_statistics = {"group": f"{last + shift}.0", "group_title": "Statistics"}
        # Where the time step runs: pass 1 in a worker, or pass 2 from the leaf files.
        self.g_time = self.g_statistics if self.blocks else self.g_aggregate

    def join_tables(self) -> list[dict[str, Any]]:
        """The ``[[join]]`` tables that are tables."""
        raw = self.data.get("join")
        return [j for j in raw if isinstance(j, dict)] if isinstance(raw, list) else []

    def denominator_join(self) -> dict[str, Any] | None:
        """The join that is the whole use of joins: the denominator, joined at source.

        Then the ratio drawn is the ratio of the run, with D taken from the table, joined per
        source row and year after the difference (montecarlo.py:3149-3154, 754-766, 866-872).
        With a ``[[step]]``, another join, or a join at file, it is None and the plan keeps a gap.
        """
        tables = self.join_tables()
        name = self.dat.get("denominator_col")
        if len(tables) != 1 or "step" in self.data or self.kind != "ratio":
            return None
        table = tables[0]
        if table.get("name") != name or table.get("at") != "source":
            return None
        return table

    @property
    def from_leaves(self) -> bool:
        """The statistics come from the leaf files under every stage (montecarlo.py:2423-2429)."""
        return self.warming is not None or self.stats.get("time_reduction") in (
            "pooled",
            "per_year",
        )

    @property
    def blocks(self) -> bool:
        """Pass 2, by blocks of targets, from the leaf files (montecarlo.py:1144, 1351-1362).

        Stage ``all`` reduces by blocks when the statistics come from the leaf files. Stage
        ``reduce`` always does, for any time reduction (montecarlo.py:2555-2742).
        """
        return self.stage == "reduce" or (self.stage == "all" and self.from_leaves)

    @property
    def statistics(self) -> bool:
        """Stage ``aggregate`` takes no statistics (montecarlo.py:1343-1350)."""
        return self.stage != "aggregate"

    def _producers(self) -> dict[str, list[dict[str, Any]]]:
        """The steps the side file declares before the tool, by node id."""
        out: dict[str, list[dict[str, Any]]] = {}
        for node, items in (self.call.get("produced_by") or {}).items():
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

    def gap(
        self,
        kind: str,
        text_: str,
        *,
        step: str | None = None,
        key: str | None = None,
        cite: str | None = None,
    ) -> None:
        """Record what the plan does not state correctly."""
        entry = {"kind": kind, "text": text_}
        for name, value in (("step", step), ("key", key), ("cite", cite)):
            if value is not None:
                entry[name] = value
        self.gaps.append(entry)

    # ------------------------------------------------------------ facts

    def files(self) -> dict[str, SourceFile]:
        """The file of each node the config names. Nothing is read.

        The tree and its siblings name their first declared leaf: one leaf holds the
        dimensions of every leaf, and the tree levels come from the config.
        """
        out: dict[str, SourceFile] = {}

        def put(node: str, text_path: Any, key: str, rename: dict[str, str] | None = None) -> None:
            if not isinstance(text_path, str) or not self.plan.has(node):
                return
            target = local(text_path, self.base)
            if target is not None:
                out[node] = SourceFile(str(target), key, dict(rename or {}))

        region = self.dat.get("region_dim" if self.format == "netcdf" else "region_col")
        rename = {str(region): SOURCE} if isinstance(region, str) and region != SOURCE else {}
        root = self.tree.get("root")
        if isinstance(root, str) and self.leaves:
            first = "/".join(self.leaves[0])
            put("tree", f"{root}/{first}/{self.leaf_file}", "tree.filename", rename)
            sibling = self.tree.get("subtract_filename")
            if isinstance(sibling, str):
                put("hist", f"{root}/{first}/{sibling}", "tree.subtract_filename", rename)
        if self.has_weights and isinstance(self.weights.get("dir"), str):
            renames: dict[str, str] = {}
            m = self.manifest or {}
            for field_name, dim in (("source_key_columns", SOURCE), ("id_fields", TARGET)):
                names = m.get(field_name)
                if isinstance(names, list) and len(names) == 1 and names[0] != dim:
                    renames[str(names[0])] = dim
                # Several id fields make one target: the plan counts the distinct tuples.
                elif isinstance(names, list) and len(names) > 1 and dim == TARGET:
                    renames.update({str(n): dim for n in names})
            stem = self.weights.get("stem", "weights")
            put("wts", f"{self.weights['dir']}/{stem}.parquet", "weights.stem", renames)
        table = self.denominator_join()
        if table is not None:
            put("denominator_table", table.get("path"), "join")
        if isinstance(self.stats.get("model_weights"), str):
            level = self.stats.get("model_weight_level")
            smme_rename = {"model": str(level)} if isinstance(level, str) else {}
            put("smme", self.stats["model_weights"], "stats.model_weights", smme_rename)
        if self.warming is not None and isinstance(self.warming.get("gmst"), str):
            put("gmst", self.warming["gmst"], "stats.warming_levels.gmst")
        if isinstance(self.output.get("dir"), str):
            put("out", f"{self.output['dir']}/{self.stem}.parquet", "output.dir")
        return out

    def _time_name(self) -> str:
        value = self.stats.get("time_col")
        return value if isinstance(value, str) and _NAME_OK.match(value) else "year"

    def _levels(self) -> list[str]:
        levels = _strings(self.tree.get("levels")) or []
        taken = {SOURCE, TARGET, WINDOW, STAT, LEVEL, self.time}
        for level in levels:
            if not _NAME_OK.match(level):
                raise AdapterError(
                    f"config {self.file}: tree.levels entry {level!r} cannot name a dimension "
                    f"of the plan. Use letters, digits and '_'"
                )
            if level in taken:
                raise AdapterError(
                    f"config {self.file}: tree.levels entry {level!r} is also a dimension the "
                    f"plan names ({', '.join(sorted(taken))}). The plan cannot draw both"
                )
        if len(set(levels)) != len(levels):
            raise AdapterError(f"config {self.file}: tree.levels lists a level twice")
        return levels

    def _expect(self) -> dict[str, list[str]]:
        raw = self.tree.get("expect")
        if not isinstance(raw, dict):
            return {}
        return {str(k): [str(v) for v in vs] for k, vs in raw.items() if isinstance(vs, list)}

    def _leaf_combos(self) -> list[tuple[str, ...]] | None:
        """The declared leaves: the cross product of expect minus each exclude cell (note 1.5)."""
        if not self.levels or set(self.expect) != set(self.levels):
            return None
        values = [self.expect[level] for level in self.levels]
        if any(not v for v in values) or math.prod(len(v) for v in values) > LEAF_LIMIT:
            return None
        cells = [
            [str(x) for x in cell]
            for cell in self.tree.get("exclude") or []
            if isinstance(cell, list) and len(cell) == len(self.levels)
        ]
        cells = [c for c in cells if any(x != "*" for x in c)]
        return [
            combo
            for combo in itertools.product(*values)
            if not any(all(x in ("*", v) for x, v in zip(c, combo, strict=True)) for c in cells)
        ]

    def _windows(self) -> list[tuple[Any, Any]]:
        raw = self.stats.get("windows")
        if not isinstance(raw, list):
            return []
        return [(w[0], w[1]) for w in raw if isinstance(w, list) and len(w) == 2]

    def _quantiles(self) -> list[float]:
        raw = self.stats.get("quantiles")
        return [float(q) for q in raw if _number(q)] if isinstance(raw, list) else []

    def level_sizes(self) -> dict[str, int]:
        """Size of each tree level: its distinct values among the declared leaves."""
        if not self.leaves:
            return {}
        return {
            level: len({combo[i] for combo in self.leaves}) for i, level in enumerate(self.levels)
        }

    def letter(self, name: str) -> str:
        """The index letter of a dimension in notation, or its name upright."""
        letters = {SOURCE: "r", TARGET: "a", self.time: "t", WINDOW: "w", STAT: "q", LEVEL: "l"}
        letters.update(self.level_letters())
        return letters.get(name) or "\\mathrm{" + name + "}"

    def level_letters(self) -> dict[str, str]:
        """One letter per tree level, none shared. A level the note does not name takes the
        first free letter of its name, then of the alphabet."""
        used = set(_TAKEN_LETTERS) | set(LEVEL_LETTERS.values())
        out: dict[str, str] = {}
        for level in self.levels:
            letter = LEVEL_LETTERS.get(level)
            if letter is None:
                pool = [c for c in f"{level.lower()}abcdefghijklmnopqrstuvwxyz" if c.isalpha()]
                letter = next((c for c in pool if c not in used), level)
                used.add(letter)
            out[level] = letter
        return out

    @property
    def leaf_file(self) -> str:
        value = self.tree.get("filename")
        return value if isinstance(value, str) else "?"

    @property
    def path_template(self) -> str:
        root = self.tree.get("root") if isinstance(self.tree.get("root"), str) else "?"
        middle = "/".join(f"<{level}>" for level in self.levels) or "<levels>"
        return f"{root}/{middle}/{self.leaf_file}"

    @property
    def value_col(self) -> str:
        value = self.dat.get("value_col", "value")
        return value if isinstance(value, str) else "value"

    @property
    def aggregated_level(self) -> str:
        """D2 once the weights moved the data to target regions. A passthrough stays on D1."""
        return "D2" if self.has_weights else "D1"

    @property
    def stem(self) -> str:
        value = self.output.get("stem", "statistics")
        return value if isinstance(value, str) else "statistics"

    # ------------------------------------------------------------ build

    def build(self) -> tuple[Flow, tuple[Any, ...]]:
        if self.inspect and self.has_weights:
            self._read_manifest()
        if self.stage == "reduce":
            aggregated = self._reduce_input()
        else:
            values = self._tree()
            if self.has_weights:
                self._weights()
                aggregated = self._kinds(values)
            else:
                aggregated = self._passthrough(values)
        if self.statistics:
            means = self._time_reduction(aggregated)
            self._statistics(means)
        self._groups()
        self._checks()
        self._gaps_of_the_plan()
        spec = self._spec()
        flow = Flow.from_spec(spec)
        for check in self.plan.checks:
            flow.check(
                check.label, check.status, node=check.node, detail=check.detail, key=check.key
            )
        return flow, tuple(self.plan.checks)

    def _spec(self) -> FlowSpec:
        name = Path(self.file).name
        title = f"Plan of {name} · cil_regionalization"
        reduction = (
            "warming levels" if self.warming is not None else self.stats.get("time_reduction")
        )
        count = "?" if self.leaves is None else f"{len(self.leaves):,}"
        parts = [
            str(self.kind or "kind ?") if self.has_weights else "passthrough, no [weights]",
            str(reduction or "time reduction ?"),
            f"{count} leaves",
            f"pooled over {', '.join(self.sample) or '?'}",
            f"drawn for stage {self.stage}",
        ]
        caveats: list[str] = []  # every layout prints the plan sentence from meta.plan
        if synthetic(self.body):
            caveats.insert(0, "The config is synthetic. It is not a real run.")
        notes: list[str] = []
        read = [level for level in self.levels if level in READ_BY_OKASA]
        if read:
            notes.append(
                f"The meaning of {', '.join(read)} is okasa's reading of the name. The guide "
                f"of the library names the batch, the RCP, the climate model and the "
                f"socioeconomic scenario as levels, and not this one "
                f"(docs/guide/pipeline.md:3-5)."
            )
        raw: dict[str, Any] = {
            "id": "plan_"
            + "".join(c if c.isalnum() or c in "_.-" else "_" for c in Path(name).stem),
            "title": title,
            "subtitle": " · ".join(parts),
            "provenance": {
                "repository": REPOSITORY,
                "commit": COMMIT,
                "paths": [self.file],
                "note": "Derived by okasa.adapters.cil_regionalization from the config file. "
                "Schema facts from the library at 70c4ab5.",
            },
            "schematic": True,
            "dimensions": self._dimensions(),
            "symbols": self._symbols(),
            "caveats": caveats,
            "notes": notes,
            "nodes": self.plan.nodes,
            "edges": self.plan.edges,
            "groups": self.plan.groups,
            "meta": {
                "plan": {
                    "adapter": "cil_regionalization",
                    "follows": FOLLOWS,
                    "stage": self.stage,
                    "complete": not self.gaps,
                    "gaps": self.gaps,
                    **({"inspect": True} if self.inspect else {}),
                }
            },
        }
        path = self._main_path()
        if path:
            raw["main_path"] = path
        spec = from_dict(raw, origin=self.file)
        assert isinstance(spec, FlowSpec)
        return spec

    def _dimensions(self) -> dict[str, Any]:
        dims: dict[str, Any] = {
            SOURCE: {"symbol": "r", "role": "spatial", "label": self._source_label()},
            self.time: {"symbol": "t", "role": "time", "label": "year"},
        }
        if self.has_weights:
            dims[TARGET] = {
                "symbol": "a",
                "role": "target",
                "label": "target region. Set by manifest id_fields",
            }
        letters = self.level_letters()
        for level in self.levels:
            dims[level] = {
                "label": MEANINGS.get(level, f"tree level {level}"),
                "symbol": letters[level],
                # Roles of the production levels (methods review A4, G2). Others: other.
                "role": TREE_ROLES.get(level, "other"),
            }
        if self.warming is None and self.windows:
            dims[WINDOW] = {
                "symbol": "w",
                "role": "time",
                "label": "time window",
                "size": len(self.windows),
            }
        elif self.warming is not None:
            # The output column window holds the impact span alone (montecarlo.py:2630-2643).
            dims[WINDOW] = {"symbol": "w", "role": "time", "label": "impact span of a period"}
            dims[LEVEL] = {"symbol": "l", "role": "physical", "label": "warming level"}
        labels = self.statistic_labels()
        size = len(labels) or None
        dims[STAT] = {
            "symbol": "q",
            "role": "statistic",
            "label": f"statistic: {', '.join(labels) or '?'}",
            **({"size": size} if size else {}),
        }
        return dims

    def dim_values(self) -> dict[str, tuple[str, ...]]:
        """The labels of the statistic dimension, as the plan lists them."""
        raw = self.stats.get("quantiles")
        labels = list_values(text(raw)) if isinstance(raw, list) else None
        if not labels:
            return {}
        return {STAT: tuple((["mean"] if self.include_mean else []) + labels)}

    def statistic_labels(self) -> list[str]:
        """The labels of the statistic column, as the library writes them (stats.py:1069-1073)."""
        return (["mean"] if self.include_mean else []) + [quantile_label(q) for q in self.quantiles]

    def _source_label(self) -> str:
        """The source dimension. Its name in the tool is the artifact's source key column
        from the manifest (montecarlo.py:2992-2999, NetCDF reader only). hierid is the plan's
        name."""
        label = "impact region (source). hierid is the plan's name"
        if not self.has_weights:
            return label
        keys = self.manifest.get("source_key_columns") if self.manifest else None
        if isinstance(keys, list) and keys:
            return f"{label}. The manifest's source key columns: {', '.join(map(str, keys))}"
        return f"{label}. The tool uses the source key column of the weights manifest"

    def _symbols(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = [
            {"symbol": "W", "label": "weights of the artifact"},
            {
                "symbol": "m",
                "label": f"member: one value of each of {', '.join(self.sample) or '?'}",
            },
        ]
        if self.stats.get("model_weights") is not None:
            out.append({"symbol": "\\omega", "label": "SMME model weight of a member"})
        if self.warming is not None:
            w = self.warming
            out += [
                {
                    "symbol": "\\theta",
                    "label": "a warming level",
                    "value": text(w.get("levels", "?")),
                },
                {
                    "symbol": "h",
                    "label": "half width of a level band",
                    "value": text(w.get("half_width", "?")),
                },
                {"symbol": "\\delta", "label": "offset", "value": text(w.get("offset", "?"))},
                {
                    "symbol": "R",
                    "label": "reference period",
                    "value": text(w.get("reference_period", "?")),
                },
                {"symbol": "G_p", "label": "gmst_span of period p"},
                {"symbol": "I_p", "label": "impact_span of period p"},
            ]
        return out

    def _main_path(self) -> list[str]:
        """The path of the values from the tree to the statistics file, in run order."""
        if self.has_weights and self.kind is None:
            return []
        path: list[str] = []
        if self.stage != "reduce":
            path += self.pre_path("tree")
            path.append("tree")
            if self.plan.has("subtract"):
                path += ["subtract", "diff"]
            if self.has_weights:
                path.append(MEMBER[str(self.kind)])
        path.append("leaves")
        if not self.statistics:
            return path
        # The mean is the first sibling. The spine of a plan without a main path takes the first
        # of two steps that tie, so the authored path agrees with it.
        last = "mean" if self.plan.has("mean") else "quantiles"
        path += [self.time_op, "means", last]
        if self.plan.has("stack"):
            path += [f"stat_{last}", "stack"]
        if self.has_weights:
            path += ["statistics", "attach_share"]
        path.append("out")
        return path

    def pre_path(self, node: str) -> list[str]:
        """The nodes drawn before ``node``: the raw array and the steps declared for it."""
        if not self.plan.has(f"{node}_in"):
            return []
        steps = [n["id"] for n in self.plan.nodes if n["id"].startswith(f"pre_{node}_")]
        return [f"{node}_in", *steps]

    # ------------------------------------------------------------ nodes

    def _tree(self) -> str:
        r = self.rec
        sizes = self.level_sizes()
        count = "?" if self.leaves is None else f"{len(self.leaves):,}"
        variables: dict[str, Any] = {}
        if _NAME_OK.match(self.value_col):
            variables[self.value_col] = {"symbol": "V", "label": "value column (data.value_col)"}
        denominator = self.dat.get("denominator_col")
        joined_denominator = self.denominator_join() is not None
        if isinstance(denominator, str) and _NAME_OK.match(denominator) and not joined_denominator:
            variables[denominator] = {"symbol": "D", "label": "denominator column"}
        notes = [
            f"Leaf path: {self.path_template}.",
            "A leaf that holds statistics is refused at every read (statistics_input.py:27-63, "
            "montecarlo.py:2961-2974).",
        ]
        if self.leaves is not None:
            product = " × ".join(str(len(self.expect[level])) for level in self.levels)
            excluded = math.prod(len(self.expect[level]) for level in self.levels) - len(
                self.leaves
            )
            notes.append(f"{count} leaves: {product} declared, {excluded} excluded (tree.exclude).")
        if self.format == "netcdf":
            region = self.dat.get("region_dim", "?")
            notes.append(
                f"NetCDF leaves: variable {self.value_col} on dimension {region} "
                f"(data.region_dim). The region dimension becomes the artifact's single "
                f"source key column. Other dimensions pass through. The config does not name them."
            )
        else:
            notes.append(
                f"{self.format} leaves: the artifact's source key columns, {self.value_col} and "
                f"{self.time}. Every other column passes through. The config does not name them."
            )
        records = r.refs(
            "tree.root",
            "tree.levels",
            "tree.filename",
            *[(f"tree.expect.{level}", {"dim": level}) for level in self.levels],
            "tree.exclude",
            ("data.format", {"default": "parquet"}),
            (
                "data.value_col",
                {
                    "default": "value",
                    "dim": self.value_col if self.value_col in variables else None,
                },
            ),
            "data.denominator_col",
            ("data.region_dim", {"dim": SOURCE}),
            "data.region_labels",
            "data.region_col",
            "data.version",
            ("stats.time_col", {"dim": self.time}),
        )
        self.plan.data(
            "tree",
            label=f"Monte Carlo tree leaves · {self.leaf_file}",
            **self.g_ingest,
            level="D1",
            short=f"tree · {count} leaves",
            dims=[SOURCE, self.time, *self.levels],
            sizes=sizes,
            variables=variables,
            symbol="V",
            format=self.format if isinstance(self.format, str) else None,
            concept="draws",
            notes=notes,
            config=records,
            produced_by=self.producers.get("tree"),
        )
        self._before("tree", sizes, variables, "V")
        subtract = self.tree.get("subtract_filename")
        if not isinstance(subtract, str):
            return "tree"
        hist_vars = {self.value_col: {"symbol": "V^{\\mathrm{hist}}"}} if variables else {}
        self.plan.data(
            "hist",
            label=f"Sibling leaves · {subtract}",
            **self.g_ingest,
            level="D1",
            short="siblings",
            dims=[SOURCE, self.time, *self.levels],
            sizes=sizes,
            variables=hist_vars,
            symbol="V^{\\mathrm{hist}}",
            format=self.format if isinstance(self.format, str) else None,
            concept="draws",
            notes=[
                f"One sibling per leaf: …/<{self.levels[-1] if self.levels else 'level'}>/"
                f"{subtract}. A sibling that holds statistics is refused "
                f"(statistics_input.py:27-63, montecarlo.py:3033, 2961-2974)."
            ],
            config=r.refs("tree.subtract_filename"),
            produced_by=self.producers.get("hist"),
        )
        self._before("hist", sizes, hist_vars, "V^{\\mathrm{hist}}")
        self.plan.op(
            "subtract",
            ["tree", "hist"],
            label="subtract siblings",
            **self.g_aggregate,
            level="D1",
            short="subtract",
            symbol="V - V^{\\mathrm{hist}}",
            op="row-for-row difference before any weighting",
            formula="X_{r,t,\\ldots} = V_{r,t,\\ldots} - V^{\\mathrm{hist}}_{r,t,\\ldots}",
            caveats=["not with data.denominator_col"],
            notes=[
                # A row of either file with no match raises (montecarlo.py:3016-3075).
                "Rows match one to one on every non-value column. The columns must be equal. "
                "A row of the leaf with no match raises, and so does a row of the sibling that "
                "the leaf lacks, so the two files cover the same regions and years "
                "(montecarlo.py:3050-3071). A sibling that holds statistics is refused "
                "(statistics_input.py:27-63).",
            ],
            concept=OPS["subtract"].concept,
            **self._commutation(OPS["subtract"], joined=self.joined),
            config=r.refs("tree.subtract_filename"),
        )
        self.plan.data(
            "diff",
            label="Leaf minus its sibling, per leaf",
            **self.g_aggregate,
            level="D1",
            short="leaf values",
            symbol="X",
            variables={self.value_col: {"symbol": "X"}} if variables else {},
            concept="draws",
        )
        self.plan.edge("subtract", "diff")
        return "diff"

    def _before(
        self, node: str, sizes: dict[str, int], variables: dict[str, Any], symbol: str
    ) -> None:
        """Draw the steps declared before the tool for ``node`` (rule 8).

        The array as it was before the steps is a load of its own. Each declared step is an
        operation of the group "Before the tool", outside the tool. They end in ``node``, which
        the tool reads. A step with source ``unknown`` is drawn with its commutation unknown.
        """
        items = self.producers.get(node)
        if not items:
            return
        raw = f"{node}_in"
        raw_symbol = "V_{0}" if node == "tree" else "V^{\\mathrm{hist}}_{0}"
        self.plan.data(
            raw,
            label=f"{'Leaves' if node == 'tree' else 'Sibling leaves'} before the steps outside "
            f"the tool",
            **self.g_before,
            level="D1",
            short=f"{node} · as made",
            dims=[SOURCE, self.time, *self.levels],
            sizes=sizes,
            variables={k: {"symbol": raw_symbol} for k in variables},
            symbol=raw_symbol,
            concept="draws",
            notes=[
                "Not read by the tool. The plan states it so that the steps before the tool "
                "have an input."
            ],
        )
        previous = raw
        for i, item in enumerate(items, 1):
            unknown = item["source"] == "unknown"
            clamp = any(w in item["title"].lower() for w in CLAMP_WORDS)
            where = f"Ran in {item['by']}." if item.get("by") else "The script is not named."
            notes = [f"Outside the tool. {where} The plan does not run it."]
            if item.get("note"):
                notes.append(str(item["note"]))
            if unknown:
                notes.append("The author marked this step as not described.")
            self.plan.op(
                f"pre_{node}_{i}",
                [previous],
                label=item["title"],
                **self.g_before,
                level="D1",
                short=item["title"][:40],
                symbol="\\operatorname{clamp}" if clamp else "g",
                op="a step before the tool: " + item["title"],
                concept="transform",
                commutes="no" if clamp and not unknown else "unknown",
                notes=notes,
            )
            previous = f"pre_{node}_{i}"
        self.plan.edge(previous, node)

    def _read_manifest(self) -> None:
        directory = self.weights.get("dir")
        stem = self.weights.get("stem", "weights")
        if not isinstance(directory, str) or not isinstance(stem, str):
            self.manifest_reason = "weights.dir or weights.stem is not text"
            return
        base = local(directory, self.base)
        if base is None:
            self.manifest_reason = (
                f"weights.dir {directory} is a URI. A plan reads local files only"
            )
            return
        self.manifest, reason = read_small_json(base / f"{stem}.manifest.json")
        self.manifest_reason = reason or ""

    def _weights(self) -> None:
        r = self.rec
        stem = self.weights.get("stem", "weights")
        weight = self.weights.get("weight")
        variables = (
            {weight: {"label": "weight column (weights.weight)"}}
            if isinstance(weight, str) and _NAME_OK.match(weight)
            else {}
        )
        normalization = None
        caveats = []
        notes = [
            f"Loaded from {self.weights.get('dir', '?')}/{stem}.parquet and {stem}.manifest.json. "
            f"The pipeline never fetches. Build the artifact with cilreg run, or fetch it with "
            f"cilreg fetch and point weights.dir at the cache folder.",
            "The manifest must record normalization, source_version, id_fields, "
            "source_key_columns and weight_names.",
        ]
        if self.manifest is not None:
            normalization = self.manifest.get("normalization", "per_destination")
            if normalization not in ("per_source", "per_destination"):
                caveats.append(f"the manifest records normalization {text(normalization)}")
                normalization = None
            notes.append(
                "Manifest: "
                + "; ".join(
                    f"{key} {text(self.manifest.get(key, 'not recorded'))}"
                    for key in (
                        "normalization",
                        "source_version",
                        "regions_version",
                        "id_fields",
                        "weight_names",
                        "partial_coverage",
                    )
                )
                + "."
            )
        else:
            reason = "" if self.manifest_reason == NOT_READ else f" ({self.manifest_reason})"
            caveats.append(f"normalization ? until the manifest is read{reason}")
        concept = {
            "per_source": "weights-per-source",
            "per_destination": "weights-per-destination",
        }.get(str(normalization), "sparse-matrix")
        self.plan.data(
            "wts",
            label=f"Weights W · {stem}.parquet + {stem}.manifest.json",
            **self.g_ingest,
            short="W",
            dims=[SOURCE, TARGET],
            variables=variables,
            symbol="W",
            format="parquet",
            normalization=normalization,
            concept=concept,
            caveats=caveats,
            notes=[*notes, "Rows with weight NaN or 0 are dropped when the weights are applied."],
            config=r.refs(
                "weights.dir",
                ("weights.stem", {"default": "weights"}),
                ("weights.weight", {"dim": weight if variables else None}),
            ),
        )

    @staticmethod
    def _commutation(declared: Op, *, joined: bool = False) -> dict[str, Any]:
        """The fields ``commutes`` and ``conditions`` of a step, from the op table.

        A step the plan cannot state correctly, because a joined factor is not drawn, is
        ``unknown`` so that no square claims anything about it.
        """
        if joined:
            return {"commutes": "unknown"}
        return {"commutes": declared.commutes, "conditions": list(declared.conditions)}

    def _kinds(self, values: str) -> str:
        """The three kinds of apply_weights as one ``one_of`` group (note 1.6, 1.10)."""
        x = "X" if self._sibling() else "V"  # X is the difference, which exists with a sibling
        forms = {
            "extensive": (
                "weighted sum",
                f"Y_{{a,\\ldots}} = \\sum_r W_{{r,a}} {x}_{{r,\\ldots}}",
                ["Mass balance is checked."],
                [],
            ),
            "intensive": (
                "weighted mean over the sources with a value",
                f"Y_{{a,\\ldots}} = \\sum_r W_{{r,a}} {x}_{{r,\\ldots}} \\,/\\, "
                f"\\sum_{{r:\\, {x}_r \\ne \\mathrm{{NaN}}}} W_{{r,a}}",
                ["Only sources with a value count in the denominator."],
                [],
            ),
            "ratio": (
                "ratio of two weighted sums, over the sources with both sides",
                "Y_{a,\\ldots} = \\sum_{r \\in C_{a,\\ldots}} W_{r,a} N_{r,\\ldots} \\,/\\, "
                "\\sum_{r \\in C_{a,\\ldots}} W_{r,a} D_{r,\\ldots}",
                [
                    "N is data.value_col and D is data.denominator_col. C is the set of sources "
                    "of the target whose N and D both have a value. Both sums run over the same "
                    "sources C (apply.py:670, 678-682).",
                    *(
                        [
                            "D is the joined table, not a leaf column. It is joined per source "
                            "row and year at 'source', after the sibling difference, so it is "
                            "not differenced (montecarlo.py:3149-3154, 754-766, 866-872)."
                        ]
                        if self.denominator_join() is not None
                        else []
                    ),
                    "A row whose denominator sums to 0 is dropped, and a target left with no row "
                    "is left out as 'zero denominator'. This is not a refusal "
                    "(apply.py:698, 707-710, 724-725).",
                    "Mass balance is checked on each part.",
                    "A ratio of two sums does not commute with a sum over another axis.",
                ],
                ["no subtract_filename", "denominator_col"],
            ),
        }
        for kind in KINDS:
            op, formula, notes, needs = forms[kind]
            declared = OPS[f"apply_weights:{kind}"]
            chosen = kind == self.kind
            leaf = self.output.get("write_leaves") is True
            notes = [*notes, SHARE_NOTE + (SHARE_NOTE_LEAF if leaf else ".")]
            self.plan.op(
                MEMBER[kind],
                {"values": values, "weights": "wts"},
                label=f"apply weights ({kind})",
                **self.g_aggregate,
                level="D2",
                short=f"apply · {kind}",
                symbol=RATIO_SYMBOL if kind == "ratio" else "\\sum_r",
                op=op,
                transform={"contract": {SOURCE: TARGET}},
                formula=formula,
                needs=needs,
                needs_normalization=NEEDS[kind],
                notes=notes,
                concept=declared.concept,
                **self._commutation(declared, joined=self.joined and kind != "ratio"),
                config=self.rec.refs("data.kind") if chosen else [],
            )
            self.plan.edge(MEMBER[kind], "leaves")
        self._denominator_table()
        self._leaves_node([TARGET, self.time, *self.levels])
        return "leaves"

    def _denominator_table(self) -> None:
        """The joined table that is the denominator of a ratio, drawn as a load that feeds D."""
        table = self.denominator_join()
        if table is None:
            return
        known = {SOURCE, self.time, *self.levels}
        keys = table.get("keys")
        dims = list(
            dict.fromkeys(
                v for v in (keys.values() if isinstance(keys, dict) else ()) if v in known
            )
        )
        self.plan.data(
            "denominator_table",
            label=f"Denominator D · {Path(str(table.get('path', '?'))).name}",
            **self.g_ingest,
            short="D",
            dims=dims,
            symbol="D",
            format=table.get("format") if table.get("format") in FORMATS else None,
            concept="table",
            notes=[
                f"The join {text(table.get('name'))} is data.denominator_col. It is joined at "
                "source, per source row and year, after the sibling difference "
                "(montecarlo.py:3149-3154, 754-766, 866-872).",
            ],
        )
        self.plan.edge("denominator_table", MEMBER["ratio"], port="denominator")

    def _share_variable(self, label: str) -> dict[str, Any]:
        """The share of the weight basis, a variable that the rows of an array carry.

        A tree level named like the column is a failed check of its own, and the variable would
        take the name of a dimension, so it is left out then.
        """
        if not self.has_weights or SHARE_COLUMN in self.levels:
            return {}
        return {SHARE_COLUMN: {"symbol": SHARE_ROW_SYMBOL, "label": label}}

    def _aggregate_producers(self) -> list[dict[str, Any]]:
        """The steps of the aggregate job that made the leaf files, for stage ``reduce``."""
        by = "cilreg pipeline --stage aggregate"
        out: list[dict[str, Any]] = []
        if isinstance(self.tree.get("subtract_filename"), str):
            out.append(
                {
                    "title": "subtract the sibling of each leaf",
                    "source": "declared",
                    "by": by,
                    "note": "Not drawn: it ran in another job (montecarlo.py:3134-3142).",
                }
            )
        out.append(
            {
                "title": f"apply weights ({self.kind or 'kind ?'})",
                "source": "declared",
                "by": by,
                "note": "Not drawn: it ran in another job (montecarlo.py:3191-3202).",
            }
        )
        return out

    def _reduce_input(self) -> str:
        """Stage ``reduce``: the leaf files are the input. The tree, the subtraction and the
        weights belong to the aggregate job (montecarlo.py:1140-1141, 2555-2742)."""
        items = self.producers.get("leaves") or self._aggregate_producers()
        dims = [TARGET if self.has_weights else SOURCE, self.time, *self.levels]
        middle = "/".join(f"<{level}>" for level in self.levels) or "<levels>"
        out_dir = self.output.get("dir", "?")
        self.plan.data(
            "leaves",
            label="Aggregated leaves, read from files",
            **self.g_ingest,
            level=self.aggregated_level,
            short="Y · leaf files",
            dims=dims,
            sizes=self.level_sizes(),
            symbol="Y",
            format="parquet",
            concept="table",
            notes=[
                f"Leaf files of an aggregate job: {out_dir}/leaves/{middle}/….",
                "Stage reduce never opens the tree. It checks the leaves against their manifest, "
                "then pools them by blocks of targets (montecarlo.py:2555-2742, 2175-2236).",
                "[stats] may differ from the run that wrote the leaves (montecarlo.py:35-37). "
                "A subset of the leaves forces the counts and the model dimensions "
                "(montecarlo.py:2340-2347).",
                *(
                    [
                        "The share of the weight basis is read from the rows of the leaf files, "
                        "with the values (montecarlo.py:3204-3206, leaves.py:31-35). The leaves "
                        "manifest does not hold it. It lists only the targets a leaf left out."
                    ]
                    if self.has_weights
                    else []
                ),
            ],
            variables=self._share_variable(SHARE_LABEL),
            produced_by=items,
            config=self.rec.refs(("output.leaves_stem", {"default": self.stem})),
        )
        return "leaves"

    def _sibling(self) -> bool:
        """Whether the run takes a sibling difference: the tree names a file to subtract."""
        return isinstance(self.tree.get("subtract_filename"), str)

    def _gaps_of_the_plan(self) -> None:
        """What the plan does not state correctly. A gap is never a wrong order."""
        main = f"cil_regionalization@70c4ab5:{MC}"
        apply_node = MEMBER[self.kind] if self.kind else "leaves"
        # Where a join or a step acts: on each file, and before the weights. With a sibling the
        # file is differenced first (montecarlo.py:3115-3173).
        points = (
            "on each file before the sibling difference ('file') or on the difference before "
            "the weights ('source')"
            if self._sibling()
            else "on each file ('file') or before the weights ('source')"
        )
        for key, what, cite in (
            (
                "join",
                f"a table joined to the leaf values, {points}",
                "3115-3120, 3149-3154, 708-709",
            ),
            (
                "step",
                "a transform of each cell of the value (exp, add, multiply, min, divide or "
                f"recentre), in list order, {points}",
                "3121-3130, 3155-3164, 708-709; steps.py:28-35",
            ),
        ):
            only_denominator = key == "join" and self.denominator_join() is not None
            if key in self.data and self.stage != "reduce" and not only_denominator:
                self.gap(
                    "not-modelled",
                    f"The config sets [[{key}]], {what}. [[join]] and [[step]] are on library "
                    f"main. The plan draws neither, so the weighted sum drawn is not the sum "
                    f"the run takes.",
                    step=apply_node,
                    key=key,
                    cite=f"{main}:{cite}",
                )
        if self.warming is not None and self.statistics:
            if self.stage == "reduce":
                when = (
                    "The run assigns the levels when the reduce starts, from the GMST table, "
                    "gives each leaf the windows where its member is at a level, and takes the "
                    "span mean by blocks. This stage has no pass 1."
                )
                cite = f"{main}:2583-2586, 2270-2283, 2310, 2323-2337"
            else:
                when = (
                    "The run assigns the levels before pass 1, from the GMST table, gives each "
                    "leaf the windows where its member is at a level, and takes the span mean "
                    "in pass 2, by blocks."
                )
                cite = f"{main}:1151, 2459-2477, 2270-2283, 2310, 1144, 1351-1362"
            self.gap(
                "not-modelled",
                "The plan draws the level assignment and the span mean as one step, and they run "
                f"at different times. {when} The step states no change of dimensions.",
                step="warming",
                key="stats.warming_levels",
                cite=cite,
            )
            self.gap(
                "not-modelled",
                "The sample pooled at a (period, level) is only the members at that level, and "
                "n_bin_members is always written. The plan cannot draw a sample that changes "
                "with the level yet, so the statistics state no change of dimensions.",
                step="quantiles" if self.plan.has("quantiles") else "mean",
                key="stats.warming_levels",
                cite=f"{main}:2380-2389, 2270-2283, 2310",
            )
        self._upstream_gaps()

    def _upstream_gaps(self) -> None:
        """Steps before the tool that nobody declared (rule 8)."""
        if self.stage == "reduce":
            if not self.producers.get("leaves"):
                self.gap(
                    "upstream",
                    "The leaf files were made by an aggregate job from a tree made by steps this "
                    "plan does not show.",
                    step="leaves",
                )
            for item in self.producers.get("leaves", []):
                if item["source"] == "unknown":
                    self.gap(
                        "upstream",
                        f"A step before the tool is not described: {item['title']}.",
                        step="leaves",
                    )
            return
        nodes = ["tree"] + (["hist"] if isinstance(self.tree.get("subtract_filename"), str) else [])
        for node in nodes:
            items = self.producers.get(node) or []
            if not items:
                sibling = "The sibling leaves were" if node == "hist" else "The leaves were"
                self.gap(
                    "upstream",
                    f"{sibling} made by steps this plan does not show.",
                    step=node,
                )
            for i, item in enumerate(items, 1):
                if item["source"] == "unknown":
                    self.gap(
                        "upstream",
                        f"A step before the tool is not described: {item['title']}.",
                        step=f"pre_{node}_{i}",
                    )

    def _passthrough(self, values: str) -> str:
        """No [weights]: no spatial aggregation (note 1.2). The leaves pass as they are."""
        self.plan.edge(values, "leaves")
        self._leaves_node(None)
        return "leaves"

    def _leaves_node(self, dims: list[str] | None) -> None:
        written = self.output.get("write_leaves") is True
        leaves_stem = self.output.get("leaves_stem", self.stem)
        out_dir = self.output.get("dir", "?")
        middle = "/".join(f"<{level}>" for level in self.levels) or "<levels>"
        name = (
            f"{Path(self.leaf_file).stem}.aggregated.parquet"
            if self.has_weights
            else f"aggregated_{self.leaf_file}"
        )
        if written:
            notes = [f"Written to {out_dir}/leaves/{middle}/{name}."]
            # There is no leaves manifest without [weights] (montecarlo.py:1092-1097).
            if self.has_weights:
                notes.append(
                    f"Leaves manifest: {out_dir}/leaves/{text(leaves_stem)}.leaves.manifest.json."
                )
        else:
            notes = ["Not written (output.write_leaves is false)."]
        if self.has_weights:
            notes.append(
                "Each row holds the column weight_share beside the value, written by the weights "
                "step. The rows keep it"
                + (
                    ", and so does the leaf file (apply.py:699-704, montecarlo.py:3204-3206)."
                    if written
                    else " (apply.py:699-704)."
                )
            )
        if not self.statistics:
            notes.append(
                "Stage aggregate writes the leaf files and nothing else, so these are the output. "
                "No statistics are taken (montecarlo.py:1343-1350)."
            )
        label = "Aggregated leaves" if self.has_weights else "Leaves, passthrough"
        caveats = [] if self.has_weights else ["no [weights]: no spatial aggregation"]
        self.plan.data(
            "leaves",
            label=label,
            **self.g_aggregate,
            level=self.aggregated_level,
            short="Y · per leaf" if self.has_weights else "leaves · passthrough",
            dims=dims,
            sizes=self.level_sizes() if dims else {},
            symbol="Y",
            format="parquet" if written else None,
            concept="table",
            caveats=caveats,
            notes=notes,
            variables=self._share_variable(SHARE_LABEL),
            config=self.rec.refs(
                ("output.write_leaves", {"default": False}),
                "output.leaves_stem",
                *[
                    (f"policies.{p}", {"default": "error"})
                    for p in ("on_unmatched", "on_zero_weight", "on_absent_from_data")
                ],
                "data.group_col",
                ("run.n_workers", {"default": 1}),
            ),
        )

    @property
    def time_op(self) -> str:
        if self.warming is not None:
            return "warming"
        reduction = self.stats.get("time_reduction")
        return reduction if reduction in TIME_REDUCTIONS else "time_reduction"

    def _where_window_mean(self) -> list[str]:
        """Where the window mean runs: per leaf in a worker, or by blocks from the leaf files."""
        if self.blocks:
            return [
                "Pass 2, per block of targets, read back from the leaf files "
                "(montecarlo.py:1144, 1351-1362; pandas_blocks.py:758-788, 1064)."
            ]
        weighted = bool(self.stats.get("model_weights"))
        attached = (
            "the level columns and the model weight are" if weighted else "the level columns are"
        )
        leaf = " The leaf file keeps every year." if self.output.get("write_leaves") is True else ""
        return [
            f"Pass 1, per leaf in a worker, then {attached} attached "
            "(montecarlo.py:3263-3274, 3288-3293)."
            f"{leaf} Only the frame handed back is reduced (montecarlo.py:3083-3084)."
        ]

    def _short_window_note(self) -> str:
        """The refusal of a leaf that has no row for a year of a window (montecarlo.py:2395-2408).

        The check runs per leaf, on the years its rows hold. A year whose row holds no value is
        covered. Under per_year it is skipped (montecarlo.py:2318).
        """
        where = "2318-2321" if self.blocks else "3254-3256"
        return (
            "A leaf with no row for a year of a window is refused, since a window over fewer "
            "years than its span is another quantity. A year whose row holds no value is covered "
            f"(montecarlo.py:2395-2408, called at {where})."
        )

    def _time_reduction(self, source: str) -> str:
        r = self.rec
        op_id = self.time_op
        place = TARGET if self.has_weights else SOURCE
        rest = "\\ldots"
        if op_id == "warming":
            self._warming(source)
        elif op_id == "window_mean":
            labels = ", ".join(f"{lo}-{hi}" if lo != hi else f"{lo}" for lo, hi in self.windows)
            self.plan.op(
                "window_mean",
                {"values": source},
                label="window means",
                **self.g_time,
                level=self.aggregated_level,
                short="window means",
                symbol="\\operatorname{mean}_{t \\in w}",
                op="mean over the years of each window, NaN skipped",
                transform={"contract": {self.time: WINDOW}},
                formula=f"M_{{{self.letter(place)},w,{rest}}} = "
                f"\\operatorname{{mean}}_{{t \\in w}} Y_{{{self.letter(place)},t,{rest}}}",
                notes=[
                    f"Windows: {labels or '?'}. A label is lo-hi, or the year alone when lo = hi.",
                    "NaN values drop out of the mean, and a member whose whole window is NaN drops "
                    "out of the statistics (stats.py:13-15). A frame of statistics handed to the "
                    "window mean is refused (stats.py:1278).",
                    *([SHARE_WINDOW_NOTE] if self.has_weights else []),
                    self._short_window_note(),
                    *self._where_window_mean(),
                ],
                concept=OPS["window_mean"].concept,
                **self._commutation(OPS["window_mean"]),
                config=r.refs(
                    "stats.time_reduction",
                    ("stats.windows", {"dim": WINDOW}),
                    "stats.summation",
                ),
            )
        elif op_id == "per_year":
            first, last = self._year_bounds()
            # Rows with years in [years[0], years[1]] are kept. The year stays and there is no
            # window column (cil_regionalization/pipelines/montecarlo.py:2416-2417,
            # reduce/pandas_blocks.py:838-851, reduce/base.py:213).
            self.plan.op(
                "per_year",
                {"values": source},
                label="years first to last",
                **self.g_time,
                level=self.aggregated_level,
                short="per year",
                symbol=f"{first} \\le t \\le {last}",
                op="keeps the rows with a year in [first, last]. The year stays. No window column",
                formula=f"M_{{{self.letter(place)},t,{rest}}} = "
                f"Y_{{{self.letter(place)},t,{rest}}},\\ {first} \\le t \\le {last}",
                notes=[
                    f"Years: {text(self.stats.get('years', '?'))} (stats.years). The statistics "
                    f"are taken per year.",
                    *(
                        ["The column weight_share stays on each row (pandas_blocks.py:838-851)."]
                        if self.has_weights
                        else []
                    ),
                    "Pass 2, per block of targets, read back from the leaf files "
                    "(montecarlo.py:1144, 1351-1362; pandas_blocks.py:1019-1167).",
                ],
                concept=OPS["keep_years"].concept,
                **self._commutation(OPS["keep_years"]),
                config=r.refs("stats.time_reduction", "stats.years", "stats.summation"),
            )
        elif op_id == "pooled":
            labels = ", ".join(f"{lo}-{hi}" if lo != hi else f"{lo}" for lo, hi in self.windows)
            # No mean is taken. Each row inside a window gets the window's label, and a row
            # inside two windows counts twice. The statistics pool sample_dims and time_col
            # (cil_regionalization/reduce/base.py:129-134,
            # reduce/pandas_blocks.py:791-821, 1133-1136).
            self.plan.op(
                "pooled",
                {"values": source},
                label="window labels, no mean",
                **self.g_time,
                level=self.aggregated_level,
                short="window labels",
                symbol="t \\in w",
                op="each row inside a window gets its label. No mean. A row inside two windows "
                "counts twice",
                transform={"introduce": [WINDOW]},
                formula=f"M_{{{self.letter(place)},w,t,{rest}}} = "
                f"Y_{{{self.letter(place)},t,{rest}}},\\ t \\in w",
                notes=[
                    f"Windows: {labels or '?'}. The years stay. The statistics pool them with "
                    f"the members.",
                    *(
                        ["The column weight_share is copied with each row (pandas_blocks.py:821)."]
                        if self.has_weights
                        else []
                    ),
                    self._short_window_note(),
                    "Pass 2, per block of targets, read back from the leaf files "
                    "(montecarlo.py:1144, 1351-1362; pandas_blocks.py:1019-1167).",
                ],
                concept=OPS["label_years"].concept,
                **self._commutation(OPS["label_years"]),
                config=r.refs(
                    "stats.time_reduction",
                    ("stats.windows", {"dim": WINDOW}),
                    "stats.summation",
                ),
            )
        else:
            self.plan.op(
                "time_reduction",
                {"values": source},
                label="time reduction ?",
                **self.g_time,
                level=self.aggregated_level,
                short="time ?",
                transform={"unknown": True},
                caveats=["stats.time_reduction is not window_mean, pooled or per_year"],
                concept="reduce",
                config=r.refs("stats.time_reduction"),
            )
        warming = (
            ("Values inside the impact span at each level", "values by level")
            if self.pooled
            else ("Means over the impact span at each level", "level means")
        )
        label, short = {
            "warming": warming,
            "window_mean": ("Window means", "window means"),
            "per_year": ("Values per year", "values per year"),
            "pooled": ("Values with their window label", "values by window"),
        }.get(op_id, ("Values after the time reduction", "reduced values"))
        # A step with no stated change of dimensions leaves the output to say its own.
        stated = (
            [place, *([self.time] if self.pooled else []), WINDOW, LEVEL, *self.levels]
            if op_id == "warming"
            else None
        )
        self.plan.data(
            "means",
            label=label,
            short=short,
            symbol="M",
            **self.g_time,
            level=self.aggregated_level,
            concept="table",
            dims=stated,
            variables=self._share_variable(SHARE_MEANS_LABEL),
            config=(
                r.refs(
                    ("stats.warming_levels.levels", {"dim": LEVEL}),
                    ("stats.warming_levels.periods", {"dim": WINDOW}),
                )
                if op_id == "warming"
                else None
            ),
        )
        self.plan.edge(op_id, "means")
        return "means"

    @property
    def pooled(self) -> bool:
        """True when the years are pooled with the members, with windows or warming levels."""
        return self.stats.get("time_reduction") == "pooled"

    def _year_bounds(self) -> tuple[str, str]:
        """The first and last year of per_year as text, or the letters of the note."""
        years = self.stats.get("years")
        if isinstance(years, list) and len(years) == 2 and all(_number(y) for y in years):
            return text(years[0]), text(years[1])
        return "t_1", "t_2"

    def _warming(self, source: str) -> None:
        """Warming levels replace windows (note 1.2, 1.10)."""
        r = self.rec
        w = self.warming or {}
        members = [m for m in _strings(w.get("member")) or [] if m in self.levels]
        gmst_time = w.get("time_col", "year")
        gmst_time = (
            gmst_time if isinstance(gmst_time, str) and _NAME_OK.match(gmst_time) else "year"
        )
        value_col = w.get("value_col", "temp")
        value_col = value_col if isinstance(value_col, str) and _NAME_OK.match(value_col) else None
        dims = list(dict.fromkeys([*members, gmst_time]))
        self.plan.data(
            "gmst",
            label=f"GMST table · {Path(str(w.get('gmst', '?'))).name}",
            **self.g_ingest,
            short="GMST table",
            dims=dims,
            variables={value_col: {"symbol": "T"}} if value_col and value_col not in dims else {},
            symbol="T",
            format="csv",
            concept="gmst",
            notes=[
                "One temperature series per member. The table decides which level a member reaches."
            ],
            config=r.refs(
                "stats.warming_levels.gmst",
                ("stats.warming_levels.time_col", {"default": "year", "dim": gmst_time}),
                ("stats.warming_levels.value_col", {"default": "temp"}),
                ("stats.warming_levels.sep", {"default": ","}),
            ),
        )
        member = ",".join(self.letter(m) for m in members) or "m"
        place = self.letter(TARGET)
        # Warming levels work with window_mean or pooled. Only per_year is refused
        # (cil_regionalization/pipelines/montecarlo.py:58-60, 607-612).
        if self.pooled:
            span = (
                f"M_{{{place},w,t,\\ldots}} = Y_{{{place},t,\\ldots}},\\ t \\in I_p",
                "t \\in I_p",
                "labels the rows inside the impact span of the period where a member reaches a "
                "level. No mean. The statistics pool the years with the members",
            )
        else:
            span = (
                f"M_{{{place},w,\\ldots}} = \\operatorname{{mean}}_{{t \\in I_p}} "
                f"Y_{{{place},t,\\ldots}}",
                "\\operatorname{mean}_{t \\in I_p}",
                "mean over the impact span of the period where a member reaches a level",
            )
        self.plan.op(
            "warming",
            [(source, "values"), "gmst"],
            label="warming levels",
            **self.g_time,
            level=self.aggregated_level,
            short="level per member",
            symbol=span[1],
            op=span[2],
            # Two steps of the run are drawn as one, and they run at different times. The step
            # states no change of dimensions, so no order is implied (a gap of the plan).
            transform={"unknown": True},
            formula=[
                f"\\bar{{T}}_{{{member},p}} = \\operatorname{{mean}}_{{y \\in G_p}} "
                f"(T_{{{member},y}} - \\operatorname{{mean}}_{{u \\in R}} T_{{{member},u}} "
                f"+ \\delta)",
                f"\\theta_{{{member},p}} \\in \\Theta,\\ \\lvert \\bar{{T}}_{{{member},p}} - "
                f"\\theta_{{{member},p}} \\rvert \\le h",
                span[0],
            ],
            caveats=["which member reaches which level depends on the GMST table"],
            notes=[
                "The level is the first declared level whose band holds the mean. Bands may not "
                "overlap.",
                # The output column window holds the impact span alone. warming_level is a
                # separate column (montecarlo.py:2630-2643).
                "Output columns: window holds the impact span label, warming_level the level.",
                # join filters members by value. It does not map columns
                # (cil_regionalization/warming_levels.py:334-402).
                "join filters the members by their values. The GMST columns are named by member.",
                (
                    "Not modelled. The run assigns the levels when the reduce starts, from the "
                    "GMST table (montecarlo.py:2583-2586). This stage has no pass 1. Each leaf "
                    "gets the windows where its member is at a level (montecarlo.py:2270-2283, "
                    "2310). The span is taken per block of targets (montecarlo.py:1351-1362). "
                    f"{WHOLE_SPANS} The plan draws these as one step."
                    if self.stage == "reduce"
                    else "Not modelled. The run assigns the levels before pass 1, from the GMST "
                    "table (montecarlo.py:1151, 2459-2477). Each leaf gets the windows where its "
                    "member is at a level (montecarlo.py:2270-2283, 2310). The span is taken in "
                    "pass 2, per block of targets (montecarlo.py:1144, 1351-1362). "
                    f"{WHOLE_SPANS} The plan draws these as one step."
                ),
            ],
            concept="warming-levels",
            commutes="unknown",
            config=r.refs(
                "stats.warming_levels",
                "stats.warming_levels.member",
                "stats.warming_levels.reference_period",
                "stats.warming_levels.offset",
                "stats.warming_levels.levels",
                "stats.warming_levels.half_width",
                "stats.warming_levels.smoothing",
                "stats.warming_levels.join",
                "stats.warming_levels.periods",
                "stats.time_reduction",
            ),
        )

    def _stat_dims(self) -> list[str]:
        """Dimensions of the statistics: the target, the kept levels, the time and the label."""
        place = TARGET if self.has_weights else SOURCE
        kept = [lv for lv in self.levels if lv not in self.sample]
        dims = [place, *kept]
        if self.time_op == "per_year":
            dims.append(self.time)
        elif self.warming is not None:
            dims += [WINDOW, LEVEL]
        else:
            dims.append(WINDOW)
        return [*dims, STAT]

    def _statistics(self, means: str) -> None:
        """Pooled statistics over sample_dims (note 1.7 step 8, 1.10).

        The library runs one function, ``pooled_statistics`` (stats.py:1484). The plan draws
        two siblings on the same input, ``mean`` and ``quantiles``, and both write the
        statistics table. Under warming levels the sample pooled at a (period, level) is only
        the members at that level, which the plan cannot draw (a gap), so those steps state no
        change of dimensions.
        """
        r = self.rec
        inputs = {"values": means}
        weighted = isinstance(self.stats.get("model_weights"), str)
        level = self.stats.get("model_weight_level")
        if weighted:
            self._smme_node(level)
            inputs["model_weights"] = "smme"
        known_dims = {SOURCE, TARGET, self.time, *self.levels}
        pooled = [d for d in self.sample if d in known_dims and d in self.levels]
        odd = [d for d in self.sample if d not in pooled]
        letters = ",".join(self.letter(d) for d in self.sample) or "?"
        sup = "^{\\omega}" if weighted else ""
        place = self.letter(TARGET if self.has_weights else SOURCE)
        span = "t" if self.time_op == "per_year" else "w"
        # Under pooled the statistics pool sample_dims plus time_col
        # (cil_regionalization/reduce/base.py:129-134, reduce/pandas_blocks.py:1133-1136).
        # The member index is the letters of the sample dimensions the step removes
        mem = ",".join(self.letter(d) for d in self.sample) or "m"
        wmem = self._weight_index(mem)
        over, row = (
            (f"_{{{mem},\\, t \\in w}}", f"w,t,{mem}")
            if self.pooled
            else (f"_{{{mem}}}", f"{span},{mem}")
        )
        reduced = [*pooled, self.time] if self.pooled and self.time not in pooled else list(pooled)
        method = self.stats.get("quantile_method")
        labels = self.statistic_labels()
        n_quantiles = len(self.quantiles)
        unknown = self.warming is not None  # the sample changes with the level: no stated change
        stat_dim = None if unknown else STAT
        target = "statistics" if self.has_weights else "out"
        # Two steps that write one array would read as alternatives (scene/dimflow.py). The
        # siblings write an array each, and one step stacks the rows into the statistics table
        # (stats.py:1497, the column order 1498, and in pass 2 pandas_blocks.py:373).
        both = self.include_mean and bool(self.quantiles)
        into_mean = "stat_mean" if both else target
        into_quantiles = "stat_quantiles" if both else target
        common = [
            "Identity is every column except sample_dims, the value, the model weight and "
            "weight_share. Only sample_dims are pooled (stats.py:1461-1467).",
            "The run takes the weights, then the window means, then the statistics "
            "(montecarlo.py:3191-3202, 3266-3272, 1379-1390).",
            "Statistics handed back as input are refused here too (stats.py:1433, "
            "statistics_input.py:27-63).",
            "Also refused, with an error: infinite values in a window or in the pooled sample "
            "(stats.py:1302, 1460, 1505), duplicate rows (stats.py:1309-1318, 1472-1477; "
            "apply.py:627-632) and a window that selects no rows (stats.py:1337-1341; "
            "montecarlo.py:2311-2317). These are facts of the data.",
        ]
        caveats = (
            [f"pools {', '.join(odd)}, which is not a tree level the plan knows"] if odd else []
        )
        block_keys = (
            ["reduce.pandas.memory_gb", "reduce.pandas.targets_per_block"] if self.blocks else []
        )
        first = True
        if self.include_mean:
            mean_expr = (
                f"\\sum{over} \\omega_{{{wmem}}} M_{{{place},{row},\\ldots}} \\,/\\, "
                f"\\sum{over} \\omega_{{{wmem}}}"
                if weighted
                else f"\\operatorname{{mean}}{over} M_{{{place},{row},\\ldots}}"
            )
            notes = [
                *common[:1],
                "A weighted mean of the window means, by the SMME model weight ω of the member. "
                "Every member counts equally without model weights."
                if weighted
                else "Every member counts equally: no model weights are set.",
                "A member whose whole window is NaN drops out of the statistics (stats.py:13-15).",
                *common[1:],
            ]
            self.plan.op(
                "mean",
                inputs,
                label="mean over the sample",
                **self.g_statistics,
                level="D3",
                short="mean",
                symbol=f"\\bar{{M}}{sup}_{{{letters}}}",
                op=f"mean over {', '.join(self.sample) or '?'}"
                + (" and the years of each window" if self.pooled else ""),
                transform={"unknown": True}
                if unknown
                else {"reduce": reduced, "introduce": {STAT: 1}},
                formula=f"z_{{{place},{span},\\mathrm{{mean}},\\ldots}} = {mean_expr}",
                caveats=caveats,
                notes=notes,
                concept=OPS["mean"].concept,
                **self._commutation(OPS["mean"], joined=unknown),
                config=r.refs(
                    "stats.sample_dims",
                    ("stats.include_mean", {"default": True, "dim": stat_dim}),
                    ("stats.include_n_members", {"default": False}),
                    "stats.model_dims",
                    *block_keys,
                ),
            )
            self.plan.edge("mean", into_mean)
            first = False
        if self.quantiles or not self.include_mean:
            value = {
                "inverted_cdf": "\\min \\{ M_{(k)} : F_k \\ge q \\}",
                "lower_step": "M_{(k)},\\ k = \\operatorname{searchsorted}(F, q) - 1",
                "linear": "\\operatorname{quantile}_q(M)",
            }.get(str(method))
            cases = [{"value": value, "when": f"q a quantile, method {method}"}] if value else []
            lhs = f"z_{{{place},{span},q,\\ldots}}"
            notes = [*common[:1]]
            if method == "inverted_cdf":
                notes.append("$F_k$ is the cumulative weight share of the sorted values $M_{(k)}$.")
            elif method == "lower_step":
                notes.append("Below the first step the value is −inf.")
                notes.append(
                    "Under lower_step the q50 of members that count equally is their plain "
                    "median, as the historical tool gave it, and not a point of the step. The "
                    "column plain_median marks it (stats.py:199-207, 671-683). This is a change "
                    "of the definition of q50 and not a condition of commutation. A quantile "
                    "never commutes with a sum."
                )
            elif method == "linear":
                notes.append("numpy.quantile with method linear.")
            notes += [
                *common[1:],
                *([] if both else [self._crossing_note(method)]),
                "Quantiles are order statistics: they do not commute with a sum over another axis.",
            ]
            self.plan.op(
                "quantiles",
                inputs,
                label="quantiles over the sample",
                **self.g_statistics,
                level="D3",
                short="quantiles",
                symbol=f"Q{sup}_{{q;\\,{letters}}}",
                op=f"quantiles over {', '.join(self.sample) or '?'}"
                + (" and the years of each window" if self.pooled else ""),
                transform={"unknown": True}
                if unknown
                else {"reduce": reduced, "introduce": {STAT: n_quantiles or None}},
                formula={"lhs": lhs, "cases": cases} if cases else None,
                caveats=[*caveats, *(["pointwise, not additive"] if self.quantiles else [])],
                notes=notes,
                concept=OPS["quantiles"].concept,
                **self._commutation(OPS["quantiles"], joined=unknown),
                config=r.refs(
                    "stats.sample_dims",
                    ("stats.quantiles", {"dim": stat_dim}),
                    "stats.quantile_method",
                    *(
                        []
                        if not first
                        else [("stats.include_mean", {"default": True, "dim": stat_dim})]
                    ),
                    *([] if not first else [("stats.include_n_members", {"default": False})]),
                    *([] if not first else ["stats.model_dims"]),
                    *([] if not first else block_keys),
                ),
            )
            self.plan.edge("quantiles", into_quantiles)
        if both:
            self._stack(target)
        self._statistics_files(labels)

    @staticmethod
    def _crossing_note(method: Any) -> str:
        """The refusal of crossing quantiles. The library checks the order on the stacked frame."""
        return "Quantiles that cross are refused (stats.py:916-978, called at 1506-1513)" + (
            ". The q50 of lower_step is exempt (stats.py:928-938)."
            if method == "lower_step"
            else "."
        )

    def _stack(self, target: str) -> None:
        """One step stacks the mean rows and the quantile rows into the statistics table."""
        dims = self._stat_dims()
        for name, label, symbol in (
            ("stat_mean", "Mean per target", "z_{\\mathrm{mean}}"),
            ("stat_quantiles", "Quantiles per target", "z_{q}"),
        ):
            self.plan.data(
                name,
                label=label,
                **self.g_statistics,
                level="D3",
                short=label.lower(),
                dims=dims,
                symbol=symbol,
                concept="table",
            )
        self.plan.op(
            "stack",
            {"mean": "stat_mean", "quantiles": "stat_quantiles"},
            label="stack the statistic rows",
            **self.g_statistics,
            level="D3",
            short="stack rows",
            symbol="\\operatorname{stack}",
            op="the mean rows and the quantile rows are one table, one row for each statistic",
            transform={"select": {STAT: self.statistic_labels()}},
            notes=[
                "The library concatenates the pieces of the statistics into one frame "
                "(stats.py:1497, column order 1498, and pandas_blocks.py:373 in pass 2), before "
                "the check of the quantile order (stats.py:1506). The plan draws the mean and the "
                "quantiles as siblings, so this step joins them.",
                self._crossing_note(self.stats.get("quantile_method")),
            ],
            concept="join",
            commutes="yes",
        )
        self.plan.edge("stack", target)

    def _weight_index(self, members: str) -> str:
        """The index of ω: the dimension the weights file holds, else the members."""
        level = self.stats.get("model_weight_level")
        if isinstance(level, str) and level in self.levels:
            return self.letter(level)
        return members

    def _smme_node(self, level: Any) -> None:
        r = self.rec
        smme_dims = [level] if isinstance(level, str) and level in self.levels else []
        names = self.stats.get("model_weight_names")
        notes = [
            f"One weight per value of {level}, constant over the other sample "
            f"dimensions, or 1 without the file. The file is read once in the parent, before "
            f"pass 1 or when the reduce starts (montecarlo.py:1182, 2583-2584). The weight of a "
            f"member is looked up in the parent (montecarlo.py:2329-2333) and attached as "
            f"model_weight per leaf or per block (pandas_blocks.py:1114-1115).",
            "A member takes the row of its own name, letter for letter, or the row declared for "
            "it in stats.model_weight_names (model_weights.py:50-52).",
        ]
        if isinstance(names, dict) and names:
            notes.append(f"Declared rows: {len(names)} member names (stats.model_weight_names).")
        self.plan.data(
            "smme",
            label=f"SMME model weights · {Path(str(self.stats['model_weights'])).name}",
            **self.g_ingest,
            short="ω · SMME",
            dims=smme_dims,
            symbol="\\omega",
            format="tsv",
            concept="model-weights",
            notes=notes,
            config=r.refs(
                "stats.model_weights",
                ("stats.model_weight_level", {"dim": level if smme_dims else None}),
                "stats.model_weight_names",
            ),
        )

    def _share_steps(self, dims: list[str]) -> None:
        """The share of the weight basis of each statistic row, and the step that attaches it.

        The share is a column that travels with the values. The weights step writes it on each
        row, and the window mean keeps its smallest value over the years with a value. After
        the statistic rows are stacked, one step sets the share of each statistic row to the
        smallest share over the members behind it, merged on the identity columns. Identity
        does not hold the statistic, so every statistic of a group has the same share
        (stats.py:1146-1169, 1461-1467, 1497-1502). Nothing here is a coverage array of the
        weights step, and nothing is taken over the years of the leaf.
        """
        weighted = isinstance(self.stats.get("model_weights"), str)
        sample = [d for d in self.sample if d in self.levels]
        over = [*sample, self.time] if self.pooled and self.time not in sample else sample
        place = self.letter(TARGET)
        span = "t" if self.time_op == "per_year" else "w"
        keep = f"{place},{span},\\ldots"
        mem = ",".join(self.letter(d) for d in sample) or "m"
        wmem = self._weight_index(mem)
        member = f"{mem},\\, t" if self.pooled else mem
        valued = (
            f"M_{{{place},w,t,\\ldots,{mem}}}"
            if self.pooled
            else f"M_{{{place},{span},\\ldots,{mem}}}"
        )
        under = f"{valued} \\ne \\mathrm{{NaN}}" + (
            f",\\ \\omega_{{{wmem}}} > 0" if weighted else ""
        )
        if self.pooled:
            under = f"t \\in w,\\ {under}"
        row = (
            f"{place},t,\\ldots,{mem}" if self.pooled or span == "t" else f"{place},w,\\ldots,{mem}"
        )
        share_dims = dims[:-1]
        self.plan.data(
            "share",
            label="Share of the weight basis per group of the statistics",
            **self.g_statistics,
            level="D3",
            short="share",
            dims=share_dims,
            symbol=SHARE_SYMBOL,
            concept="table",
        )
        years = "the year rows" if self.pooled or self.time_op == "per_year" else "the window means"
        where = (
            "Per block of targets, in the workers (pandas_blocks.py:1133-1149)."
            if self.blocks
            else "In the one process that pools the leaves (montecarlo.py:1379-1390)."
        )
        notes = [
            f"Reads the share that {years} carry. For each group of the identity columns it keeps "
            "the smallest share over the members behind it, those with a value"
            + (
                " and a model weight above 0. The weight is a column of the rows, attached "
                "before the statistics (montecarlo.py:3288-3293, pandas_blocks.py:1114-1115)"
                if weighted
                else ""
            )
            + " (stats.py:1113-1122, 1146-1169). The members are the values of the sample "
            "dimensions"
            + (" and the years of the window" if self.pooled else "")
            + ". Nothing else is reduced.",
            "The identity is every column except the sample dimensions, the value, the model "
            "weight and the share (stats.py:1461-1467). So it holds the target, the kept tree "
            "levels, the window, and the columns of the leaf that are not sample dimensions. "
            "The plan does not name those last ones.",
            "The run stacks the statistic rows and counts n_members and n_models first, then "
            "sets the share, and then checks the quantile order (stats.py:1497-1513). Under "
            "pooled and warming levels the other counts follow the checks (pandas_blocks.py:"
            "854-896, 1148-1149). The check reads values only. A group with no member behind "
            "it gets NaN, and the manifest writes null. A minimum does not commute with a sum.",
            where,
        ]
        if self.warming is not None:
            notes.append(
                "Under warming levels the members are the leaves whose GMST member is at that "
                "level in that period, and there is no model weight. After the split of the "
                "label the identity holds warming_level and window (montecarlo.py:2630-2643)."
            )
        formula = f"\\phi_{{{keep}}} = \\min_{{({member}):\\, {under}}} \\sigma_{{{row}}}"
        letters = ",".join([*(self.letter(d) for d in sample), *(["t"] if self.pooled else [])])
        self.plan.op(
            "weight_share",
            {"values": "means"},
            label="share of the weight basis",
            **self.g_statistics,
            level="D3",
            short="weight_share",
            symbol=f"\\min_{{{letters or 'm'}}}\\,\\sigma",
            op="the smallest share over the members behind each statistic, taken over the sample "
            "dimensions only",
            transform={"unknown": True}
            if self.warming is not None or not over
            else {"reduce": over},
            formula=formula,
            notes=notes,
            concept=OPS["weight_share"].concept,
            **self._commutation(OPS["weight_share"]),
        )
        self.plan.edge("weight_share", "share")
        # It runs after the stack and before the checks. It needs no value of the statistics, so
        # only a control edge states that order.
        writers = [
            e["source"]
            for e in self.plan.edges
            if e.get("target") == "statistics" and e.get("kind", "data") == "data"
        ]
        for writer in writers:
            self.plan.edge(writer, "weight_share", kind="control")
        self.plan.op(
            "attach_share",
            {"values": "statistics", "operand": "share"},
            label="write the share as the column weight_share",
            **self.g_statistics,
            level="D3",
            short="attach share",
            symbol="\\operatorname{attach}",
            op="every statistic of a group has the same share",
            transform={"broadcast": [STAT]},
            notes=[
                "The share of a group is merged onto the statistic rows on the identity columns, "
                "which do not hold the statistic (stats.py:1162-1169). The column weight_share "
                "holds it on each row. It does not change a statistic.",
            ],
            concept="join",
            commutes="yes",
        )
        self.plan.edge("attach_share", "out")

    def _statistics_files(self, labels: list[str]) -> None:
        """The statistics table, the share of the weight basis and the output files."""
        r = self.rec
        out_dir = self.output.get("dir", "?")
        dims = self._stat_dims()
        sizes = {STAT: len(labels)} if labels else {}
        if self.has_weights:
            self.plan.data(
                "statistics",
                label="Statistics before the share column",
                **self.g_statistics,
                level="D3",
                short="statistics",
                dims=dims,
                sizes=sizes,
                symbol="z",
                concept="table",
            )
            self._share_steps(dims)
        notes = [f"Written to {out_dir}/{self.stem}.parquet and {self.stem}.manifest.json."]
        notes.append(self._columns_note())
        if self.output.get("write_reduced") is True:
            # The pooled window means, one row per target, window and member, with the level
            # columns and model_weight, sorted (montecarlo.py:655-656, 1376, 1413-1417).
            notes.append(
                f"Also {self.stem}.reduced.parquet (output.write_reduced), only under stage all "
                f"with window_mean: the window means of every leaf, one row per target, window "
                f"and member, with the level columns and model_weight, sorted. Regroup reads "
                f"this file and groups targets before the statistics, in another run "
                f"(regroup.py:45-172, docs/guide/arithmetic.md:8-18)."
            )
        stat_refs: list[tuple[str, dict[str, Any]]] = (
            [
                ("stats.quantiles", {"dim": STAT}),
                ("stats.include_mean", {"default": True, "dim": STAT}),
            ]
            if self.warming is not None
            else []
        )
        self.plan.data(
            "out",
            label=f"{self.stem}.parquet + {self.stem}.manifest.json",
            **self.g_statistics,
            level="D3",
            short="statistics",
            dims=dims,
            sizes=sizes,
            symbol="z",
            format="parquet",
            concept="table",
            notes=notes,
            variables=self._share_variable(SHARE_STATISTIC_LABEL),
            config=r.refs(
                "output.dir",
                ("output.stem", {"default": "statistics"}),
                ("output.write_reduced", {"default": False}),
                *stat_refs,
            ),
        )

    def _columns_note(self) -> str:
        """The columns the run writes, with the place in the library that writes each."""
        keep = [lv for lv in self.levels if lv not in self.sample]
        window = self.time if self.time_op == "per_year" else "window"
        cols = [
            "the target id fields of the weights manifest" if self.has_weights else "the region",
            *keep,
            *(["warming_level"] if self.warming is not None else []),
            window,
            "statistic",
            self.value_col,
            "plain_median",
        ]
        counts = self.stats.get("include_n_members") is True or self.warming is not None
        pooled = self.stats.get("time_reduction") == "pooled"
        if counts:
            cols += ["n_members", *(["n_sample"] if pooled else []), "n_models"]
        if self.warming is not None:
            cols.append("n_bin_members")
        if self.has_weights:
            cols.append("weight_share")
        text_ = (
            f"Columns: {', '.join(cols)}. Statistic labels: {', '.join(self.statistic_labels())} "
            f"(stats.py:1069-1073). plain_median is True on a q50 that lower_step gives as the "
            f"plain median of members that count equally, and False on every other row "
            f"(stats.py:199-207, 671-683)."
        )
        if self.has_weights:
            text_ += (
                " weight_share is the smallest share of the weight basis over the members behind "
                "the statistic, the same for every statistic of a group (stats.py:1146-1169, "
                "1501-1502)."
            )
        text_ += (
            " The order of the columns is reduce/base.py:203-224, "
            "reduce/pandas_blocks.py:863-864 and montecarlo.py:2630-2643."
        )
        if counts:
            text_ += (
                " n_members and n_models count the members behind a statistic. They are always "
                "written under warming levels (montecarlo.py:2380-2389)."
            )
        return text_

    def _groups(self) -> None:
        """Stage groups: the passes of the run (montecarlo.py:1140-1152, 1351-1362)."""
        plan = self.plan
        before = [
            n["id"] for n in plan.nodes if n["id"].endswith("_in") or n["id"].startswith("pre_")
        ]
        plan.group(
            "before_tool",
            "stage",
            before,
            label="Before the tool",
            sublabel="outside the tool. Declared in the call file",
            tag="0",
        )
        reduce_stage = self.stage == "reduce"
        if self.warming is not None and self.stage != "aggregate":
            plan.group(
                "levels",
                "stage",
                ["gmst"],
                label="When the reduce starts · levels from the GMST table"
                if reduce_stage
                else "Before pass 1 · levels from the GMST table",
                sublabel="[stats.warming_levels]",
                tag="a",
            )
        if self.statistics and isinstance(self.stats.get("model_weights"), str):
            # The file is read once in the parent: before pass 1, or when the reduce starts
            # (montecarlo.py:1182, 2583-2584). The weight of a member is looked up in the parent
            # (montecarlo.py:2329-2333) and attached per leaf or block (pandas_blocks.py:1114-1115).
            plan.group(
                "model_weights",
                "stage",
                ["smme"],
                label="When the reduce starts · model weights, read once in the parent"
                if reduce_stage
                else "Before pass 1 · model weights, read once in the parent",
                sublabel="[stats] model_weights",
                tag="a",
            )
        pass1 = [
            "wts",
            "tree",
            "hist",
            "subtract",
            "diff",
            "denominator_table",
            *MEMBER.values(),
            "leaves",
        ]
        if self.stage == "reduce":
            pass1 = []
        if not self.blocks:
            pass1 += [self.time_op, "means"] if self.statistics else []
        plan.group(
            "apply_stage",
            "stage",
            pass1,
            label="Pass 1 · per leaf, in workers"
            if self.stage != "reduce"
            else "Leaf files from an aggregate job",
            sublabel="[tree] [data] [weights] [policies] [stats] time_reduction",
            tag="a",
        )
        if self.statistics:
            stats = [
                "mean",
                "quantiles",
                "stat_mean",
                "stat_quantiles",
                "stack",
                "statistics",
            ]
            share = ["weight_share", "share", "attach_share"]
            if self.blocks:
                # The share is set per block, in the worker, with the statistics
                # (pandas_blocks.py:1133-1149). The parent writes the file.
                plan.group(
                    "pass2",
                    "stage",
                    [self.time_op, "means", *stats, *share],
                    label="Pass 2 · per block of targets, from the leaf files",
                    sublabel="[stats] [reduce] time_reduction",
                    tag="b",
                )
                plan.group(
                    "summarize",
                    "stage",
                    ["out"],
                    label="Per run · in the parent",
                    sublabel="[output]",
                    tag="c",
                )
            else:
                plan.group(
                    "summarize",
                    "stage",
                    [*stats, *share, "out"],
                    label="Per run · pooled statistics, in the parent",
                    sublabel="[stats] [output]",
                    tag="b",
                )
        if self.has_weights and self.stage != "reduce":
            if self.kind is None:
                value = self.dat.get("kind")
                why = (
                    "[data] kind is missing"
                    if value is None
                    else f"[data] kind {text(value)} is not a kind"
                )
                sub = f"not selected: {why}"
            else:
                sub = "a normalization mismatch raises"
            plan.group(
                "kind",
                "one_of",
                list(MEMBER.values()),
                label="kind",
                sublabel=sub,
                default=MEMBER[self.kind] if self.kind else None,
            )

    # ------------------------------------------------------------ checks

    def _checks(self) -> None:
        self._check_keys()
        self._check_tree()
        self._check_level_names()
        self._check_data()
        self._check_kind_rules()
        self._check_stats()
        self._check_time_rules()
        self._check_output()
        self._check_reduce()
        self._check_files()

    def _check_level_names(self) -> None:
        """A tree level may not take the name of an output column (montecarlo.py:2772-2795).

        The library names 11 columns and the id fields of the weights artifact. The id fields
        are in the manifest, so they are checked with it (``--inspect``).
        """
        taken = [lv for lv in self.levels if lv in OUTPUT_COLUMNS]
        ids = self.manifest.get("id_fields") if self.manifest else None
        if isinstance(ids, list):
            taken += [lv for lv in self.levels if lv in ids and lv not in taken]
        known = ", ".join(OUTPUT_COLUMNS)
        self.plan.check(
            "no tree level is named like an output column",
            status_of(not taken),
            node="tree",
            key="tree.levels",
            detail=(f"tree level {taken[0]} is also an output column. " if taken else "")
            + f"The 11 names: {known}, besides the id fields of the weights artifact. "
            + "Raises (message at montecarlo.py:2772-2795, called at 1178-1181)",
        )

    @property
    def stat_node(self) -> str | None:
        """The statistics step a check of [stats] belongs to."""
        for node in ("quantiles", "mean"):
            if self.plan.has(node):
                return node
        return None

    def _check_kind_rules(self) -> None:
        """denominator_col and passthrough rules (apply.py:590-596, montecarlo.py:714-738)."""
        c = self.plan.check
        denominator = self.dat.get("denominator_col") is not None
        kind = self.dat.get("kind")
        if self.has_weights and kind in KINDS:
            c(
                "data.denominator_col is set for a ratio and only for a ratio",
                status_of(denominator == (kind == "ratio")),
                node=MEMBER[str(kind)],
                key="data.denominator_col",
                detail=(
                    "a ratio needs data.denominator_col. "
                    if kind == "ratio"
                    else f"kind {kind} takes no data.denominator_col. "
                )
                + "Raises (message at cil_regionalization/apply.py:590-596)",
            )
        if self.has_weights:
            return
        reduction = self.stats.get("time_reduction")
        c(
            "without [weights], time_reduction is window_mean",
            status_of(reduction not in ("pooled", "per_year")),
            node="leaves",
            key="stats.time_reduction",
            detail="passthrough has no leaf files to pool. pooled and per_year raise "
            "(message at montecarlo.py:732-738)",
        )
        if self.format == "netcdf":
            c(
                "without [weights], NetCDF leaves name data.region_col",
                status_of(self.dat.get("region_col") is not None),
                node="tree",
                key="data.region_col",
                detail="Raises without it (message at montecarlo.py:721-726)",
            )
        c(
            "without [weights], no data.denominator_col",
            status_of(not denominator),
            node="leaves",
            key="data.denominator_col",
            detail="a denominator needs weights. Raises (message at montecarlo.py:714-720)",
        )

    def _check_time_rules(self) -> None:
        """Years pooled with members, windows and spans (montecarlo.py:584-589, stats.py:1292-1297,
        warming_levels.py)."""
        c = self.plan.check
        if self.stats.get("time_reduction") in ("pooled", "per_year"):
            c(
                "stats.time_col is not in stats.sample_dims",
                status_of(self.time not in self.sample),
                node=self.stat_node,
                key="stats.sample_dims",
                detail=f"under {self.stats.get('time_reduction')} the statistics pool or keep "
                f"{self.time} themselves. Raises (message at montecarlo.py:584-589)",
            )
        if self.windows and self.warming is None:
            problem = _windows_problem(self.windows)
            c(
                "each window has lo ≤ hi and a label of its own",
                status_of(problem is None),
                node=self.time_op,
                key="stats.windows",
                detail=(f"{problem}. " if problem else "")
                + "A label is lo-hi, or the year alone. Raises (message at "
                "cil_regionalization/stats.py:1292-1297)",
            )
        if self.warming is not None:
            self._check_bands()

    def _check_bands(self) -> None:
        """Spans, levels and bands of warming levels (warming_levels.py:178-187, 448-468)."""
        c = self.plan.check
        w = self.warming or {}
        spans = [("reference_period", w.get("reference_period"))]
        periods = [p for p in w.get("periods") or [] if isinstance(p, dict)]
        for index, period in enumerate(periods):
            spans += [(f"periods.{index}.{k}", period.get(k)) for k in ("gmst_span", "impact_span")]
        bad = [name for name, span in spans if span is not None and not _span(span)]
        c(
            "every span is [first, last] in whole years, first ≤ last",
            status_of(not bad),
            node="warming",
            key=f"stats.warming_levels.{bad[0]}" if bad else "stats.warming_levels.periods",
            detail=(f"not a span: {', '.join(bad)}. " if bad else "")
            + "Raises (message at cil_regionalization/warming_levels.py:178-187)",
        )
        levels = [v for v in w.get("levels") or [] if _number(v)]
        half: Any = w.get("half_width")
        impact = [text(p.get("impact_span")) for p in periods]
        problem = None
        if len(set(levels)) < len(levels):
            problem = "a level is repeated"
        elif len(set(impact)) < len(impact):
            problem = "an impact span is repeated"
        elif _number(half) and half > 0:
            ordered = sorted(levels)
            close = [(a, b) for a, b in itertools.pairwise(ordered) if b - a < 2 * half]
            if close:
                problem = f"the bands of {text(close[0][0])} and {text(close[0][1])} overlap"
        c(
            "levels, impact spans and level bands do not repeat or overlap",
            status_of(problem is None),
            node="warming",
            key="stats.warming_levels.periods"
            if problem and "span" in problem
            else "stats.warming_levels.levels",
            detail=(f"{problem}. " if problem else "")
            + "A band is level ± half_width. Bands that only touch are not flagged. Raises "
            "(message at warming_levels.py:448-468)",
        )

    def _check_reduce(self) -> None:
        """[reduce] is pandas. The blocks are sized by one budget (reduce/base.py:28-66)."""
        c = self.plan.check
        kind = self.rec.value("reduce.kind")
        if kind is not None:
            c(
                "reduce.kind is pandas",
                status_of(kind == "pandas"),
                node=self.stat_node,
                key="reduce.kind",
                detail=f"{PYDANTIC}. pandas is the only kind "
                f"(cil_regionalization/reduce/base.py:65)",
            )
        memory = self.rec.value("reduce.pandas.memory_gb")
        if memory is not None:
            c(
                "reduce.pandas.memory_gb is greater than 0",
                status_of(_number(memory) and memory > 0),
                node=self.stat_node,
                key="reduce.pandas.memory_gb",
                detail="raises even when no leaf files are reduced. "
                + PYDANTIC
                + " (reduce/base.py:47)",
            )
        per_block = self.rec.value("reduce.pandas.targets_per_block")
        if per_block is not None:
            c(
                "reduce.pandas.targets_per_block is a whole number of at least 1",
                status_of(_integer(per_block) and per_block >= 1),
                node=self.stat_node,
                key="reduce.pandas.targets_per_block",
                detail=PYDANTIC + " (reduce/base.py:50). The size must also be a whole multiple "
                "of the row groups of the leaves. The library checks that at run time, from the "
                "leaves manifest (pandas_blocks.py:229-237)",
            )
        if memory is not None and per_block is not None:
            c(
                "reduce.pandas takes memory_gb or targets_per_block, not both",
                "fail",
                node=self.stat_node,
                key="reduce.pandas.targets_per_block",
                detail="Raises when the config is loaded, under every stage (reduce/base.py:53-61)",
            )

    def _check_keys(self) -> None:
        c = self.plan.check
        unknown: list[str] = []
        for section, keys in SECTIONS.items():
            table = self.data if not section else self.rec.value(section)
            if not isinstance(table, dict):
                continue
            unknown += [f"{section}.{k}" if section else k for k in table if k not in keys]
        if isinstance(self.warming, dict):
            for index, period in enumerate(self.warming.get("periods") or []):
                if isinstance(period, dict):
                    unknown += [
                        f"stats.warming_levels.periods.{index}.{k}"
                        for k in period
                        if k not in ("gmst_span", "impact_span")
                    ]
        refused = [k for k in unknown if k in REFUSED_KEYS]
        unknown = [k for k in unknown if k not in REFUSED_KEYS]
        for key in unknown:
            self.gap(
                "unknown-key",
                f"The config sets {key}. The adapter does not know it, and the library "
                f"refuses unknown keys. If it names a step, the plan does not show it.",
                key=key,
                cite="cil_regionalization@70c4ab5:cil_regionalization/config.py:65-69",
            )
        for key in refused:
            c(
                f"{key} is not set. The library refuses it",
                "fail",
                node=MEMBER[self.kind] if self.kind else "leaves",
                key=key,
                detail=f"{key} is replaced by steps and raises when the config is loaded. "
                f"Declare {REFUSED_KEYS[key]} (montecarlo.py:275-285). The plan does not draw "
                f"[[join]] or [[step]], and states them as a gap",
            )
        former = [k for k in ("stats.pool_years",) if self.rec.has(k)]
        former += [
            f"stats.{k} = legacy"
            for k in ("quantile_method", "summation")
            if self.stats.get(k) == "legacy"
        ]
        c(
            "every key is a key of the pipeline schema",
            status_of(not unknown),
            key=unknown[0] if unknown else None,
            detail=(f"unknown: {', '.join(unknown)}. " if unknown else "")
            + "Every section is strict. An unknown key raises: "
            + PYDANTIC
            + " (config.py:65-69)",
        )
        c(
            "no former key or value",
            status_of(not former),
            key="stats.pool_years"
            if "stats.pool_years" in former
            else (f"stats.{former[0].split()[0].split('.')[1]}" if former else None),
            node=self.stat_node,
            detail=(f"found: {', '.join(former)}. " if former else "")
            + "pool_years and the value legacy raise with a named fix (montecarlo.py:491-509)",
        )
        required = list(REQUIRED)
        if self.has_weights:
            required += WEIGHTS_REQUIRED
        missing = [k for k in required if not self.rec.has(k)]
        c(
            "the required keys are set",
            status_of(not missing),
            key=missing[0] if missing else None,
            detail=(f"missing: {', '.join(missing)}. " if missing else "")
            + "Field required: "
            + PYDANTIC,
        )

    def _check_tree(self) -> None:
        c = self.plan.check
        levels = _strings(self.tree.get("levels"))
        expect = self.tree.get("expect")
        if levels is not None and isinstance(expect, dict):
            same = list(expect) == levels or set(expect) == set(levels)
            empty = [k for k, v in expect.items() if not (isinstance(v, list) and v)]
            c(
                "tree.expect keys equal tree.levels, each list non-empty",
                status_of(same and not empty and set(expect) == set(levels)),
                node="tree",
                key="tree.expect",
                detail="tree.expect keys … must match tree.levels … exactly",
            )
        subtract = self.tree.get("subtract_filename")
        if subtract is not None:
            c(
                "tree.subtract_filename differs from tree.filename",
                status_of(subtract != self.tree.get("filename")),
                node="subtract",
                key="tree.subtract_filename",
                detail="tree.subtract_filename equals tree.filename…",
            )
        problem = self._exclude_problem()
        c(
            "each tree.exclude entry has one declared value or * per level, not all *",
            status_of(problem is None),
            node="tree",
            key="tree.exclude",
            detail=problem
            or "tree.exclude entry … must have one value per level / leaves out every leaf / "
            "is not a declared value",
        )
        if self.levels and self.leaves is not None:
            c(
                f"the tree declares {len(self.leaves):,} leaves",
                status_of(bool(self.leaves)),
                node="tree",
                key="tree.expect",
                detail="number of leaves = Π|expect| − excluded (note 1.10)",
            )

    def _exclude_problem(self) -> str | None:
        raw = self.tree.get("exclude") or []
        if not isinstance(raw, list):
            return "tree.exclude is not a list of entries"
        for entry in raw:
            if not isinstance(entry, list) or len(entry) != len(self.levels):
                return f"tree.exclude entry {text(entry)} must have one value per level"
            if all(x == "*" for x in entry):
                return f"tree.exclude entry {text(entry)} leaves out every leaf"
            for level, value in zip(self.levels, entry, strict=True):
                if value != "*" and str(value) not in self.expect.get(level, []):
                    return (
                        f"tree.exclude entry {text(entry)}: {text(value)} is not a declared value"
                    )
        return None

    def _check_data(self) -> None:
        c = self.plan.check
        member = MEMBER[self.kind] if self.kind else None
        kind = self.dat.get("kind")
        c(
            "data.kind is extensive, intensive or ratio",
            status_of(self.kind is not None),
            node=member or "tree",
            key="data.kind",
            detail=PYDANTIC,
        )
        c(
            "data.format is parquet, csv or netcdf",
            status_of(self.format in FORMATS),
            node="tree",
            key="data.format",
            detail="never inferred from the extension. " + PYDANTIC,
        )
        netcdf = self.format == "netcdf"
        c(
            "data.format netcdf has data.region_dim",
            status_of(not netcdf or self.dat.get("region_dim") is not None),
            node="tree",
            key="data.region_dim",
            detail="data.format='netcdf' requires data.region_dim…",
        )
        netcdf_only = [
            k for k in ("region_dim", "region_labels", "region_col") if k in self.dat and not netcdf
        ]
        region_col = "region_col" in self.dat and self.has_weights
        c(
            "region_dim, region_labels and region_col only with netcdf, region_col only in "
            "passthrough",
            status_of(not netcdf_only and not region_col),
            node="tree",
            key=f"data.{netcdf_only[0]}" if netcdf_only else "data.region_col",
            detail="montecarlo.py:271-273, 287-310, 721-726, 745-750. " + RAISES,
        )
        c(
            "a ratio has [weights]",
            status_of(kind != "ratio" or self.has_weights),
            node=member or "leaves",
            key="data.kind",
            detail="a ratio needs [weights]…",
        )
        joined_names = {j.get("name") for j in self.join_tables()}
        both = (
            self.tree.get("subtract_filename") is not None
            and self.dat.get("denominator_col") is not None
            and self.dat.get("denominator_col") not in joined_names
        )
        c(
            "tree.subtract_filename is not combined with data.denominator_col",
            status_of(not both),
            node="subtract",
            key="data.denominator_col",
            detail="A denominator joined from a table is joined after the difference, so it is "
            "allowed. montecarlo.py:754-766. " + RAISES,
        )
        self._check_joins()
        if not self.has_weights:
            policies = _section(self.data, "policies")
            changed = [k for k, v in policies.items() if v != "error"]
            c(
                "without [weights], [policies] keeps its defaults",
                status_of(not changed),
                node="leaves",
                key=f"policies.{changed[0]}" if changed else "policies",
                detail="montecarlo.py:727-731. " + RAISES,
            )
        bad = [
            f"policies.{k}"
            for k, v in _section(self.data, "policies").items()
            if k in SECTIONS["policies"] and v not in POLICY_VALUES
        ]
        if bad:
            c(
                "each policy is error or skip",
                "fail",
                node="leaves",
                key=bad[0],
                detail=PYDANTIC,
            )

    def _check_joins(self) -> None:
        """Every join is used, and a joined denominator is joined at source (montecarlo.py:866-881).

        A use names the column: ``data.denominator_col``, a step's ``by`` or a later join's key.
        """
        tables = self.join_tables()
        if not tables:
            return
        c = self.plan.check
        names = [str(j.get("name")) for j in tables]
        steps = self.data.get("step")
        by = (
            {st.get("by") for st in steps if isinstance(st, dict)}
            if isinstance(steps, list)
            else set()
        )
        keyed = {v for j in tables if isinstance(j.get("keys"), dict) for v in j["keys"].values()}
        used = {self.dat.get("denominator_col")} | by | keyed
        unused = [n for n in names if n not in used]
        c(
            "every join is used by denominator_col, a step's by or a later join's key",
            status_of(not unused),
            node=MEMBER[self.kind] if self.kind else "leaves",
            key="join",
            detail=(f"joins {', '.join(unused)} are used by nothing. " if unused else "")
            + "The library refuses an unused join at load, since an unused column would be taken "
            "as a dimension (montecarlo.py:873-881)",
        )
        denominator = self.dat.get("denominator_col")
        late = [j for j in tables if j.get("name") == denominator and j.get("at") != "source"]
        if late:
            c(
                "a joined denominator is joined at source",
                "fail",
                node=MEMBER[self.kind] if self.kind else "leaves",
                key="join",
                detail="A denominator is joined at source, after the difference, so it is not "
                "differenced (montecarlo.py:866-872)",
            )

    def _check_stats(self) -> None:
        c = self.plan.check
        s = self.stats
        for key, allowed in (
            ("quantile_method", QUANTILE_METHODS),
            ("summation", SUMMATIONS),
            ("time_reduction", TIME_REDUCTIONS),
        ):
            value = s.get(key)
            c(
                f"stats.{key} is set to one of {', '.join(allowed)}",
                status_of(value in allowed),
                node=self.stat_node if key == "quantile_method" else self.time_op,
                key=f"stats.{key}",
                detail=("Field required: " + PYDANTIC if value is None else PYDANTIC),
            )
        weights_file = s.get("model_weights")
        c(
            "quantile_method is not linear with model weights",
            status_of(not (weights_file is not None and s.get("quantile_method") == "linear")),
            node=self.stat_node,
            key="stats.quantile_method",
            detail="quantile_method='linear' interpolates…",
        )
        level = s.get("model_weight_level")
        c(
            "stats.model_weights and stats.model_weight_level come together",
            status_of((weights_file is None) == (level is None)),
            node="smme",
            key="stats.model_weights",
            detail="stats.model_weights and stats.model_weight_level come together…",
        )
        if level is not None:
            c(
                "stats.model_weight_level is in stats.sample_dims and in tree.levels",
                status_of(level in self.sample and level in self.levels),
                node="smme",
                key="stats.model_weight_level",
                detail="montecarlo.py:576-583, 767-774. " + RAISES,
            )
        names = s.get("model_weight_names")
        if names is not None:
            problem = self._names_problem(names, weights_file)
            c(
                "stats.model_weight_names declares one row for each member, none empty",
                status_of(problem is None),
                node="smme",
                key="stats.model_weight_names",
                detail=(f"{problem}. " if problem else "")
                + "It needs stats.model_weights, no empty name, and no row for two members. "
                "Raises when the config is loaded (montecarlo.py:546-570)",
            )
        windows = s.get("windows")
        has_windows = isinstance(windows, list) and len(windows) > 0
        per_year = s.get("time_reduction") == "per_year"
        c(
            "windows, warming levels or per_year decide the time reduction",
            status_of(has_windows or self.warming is not None or per_year),
            node=self.time_op,
            key="stats.windows",
            detail="stats.windows must list at least one window…",
        )
        c(
            "not both stats.windows and [stats.warming_levels]",
            status_of(not (has_windows and self.warming is not None)),
            node=self.time_op,
            key="stats.warming_levels",
            detail="stats.windows and [stats.warming_levels] are both set…",
        )
        if self.warming is not None:
            self._check_warming(weights_file)
        self._check_years(per_year, has_windows)
        # The validator needs model_dims only with include_n_members or warming levels
        # (montecarlo.py:523-535). An empty list raises (514-515). Stage reduce over fewer
        # leaves than were aggregated forces counts at run time (1635-1643, 2340-2348,
        # 2381-2384). The plan draws stage all.
        model_dims = _strings(s.get("model_dims"))
        counts = s.get("include_n_members") is True or self.warming is not None
        inside = model_dims is None or set(model_dims) <= set(self.sample)
        empty = model_dims == []
        if counts:
            status: Status = status_of(bool(model_dims) and inside)
        else:
            status = status_of(inside and not empty)
        c(
            "stats.model_dims names sample dimensions when counts are written",
            status,
            node=self.stat_node,
            key="stats.model_dims",
            detail="…stats.model_dims has to name the sample dimensions… "
            + ("An empty list raises. " if empty else "")
            + "Needed with include_n_members or warming levels (montecarlo.py:514-535). "
            "Stage reduce over a subset of leaves also needs it (montecarlo.py:2340-2348)",
        )
        quantiles = s.get("quantiles", [])
        good = isinstance(quantiles, list) and all(_number(q) and 0 <= q <= 1 for q in quantiles)
        labels = [quantile_label(q) for q in quantiles] if good else []
        twice = sorted({x for x in labels if labels.count(x) > 1})
        c(
            "stats.quantiles lie in [0, 1] with unique labels",
            status_of(good and not twice),
            node=self.stat_node,
            key="stats.quantiles",
            detail="quantiles must lie in [0, 1]… "
            + (f"Repeated labels: {', '.join(twice)}. " if twice else "")
            + f"Labels: {', '.join(labels) or '?'}, as the tool writes them (stats.py:1069-1073, "
            f"1454-1458)",
        )
        c(
            "at least one statistic: include_mean or quantiles",
            status_of(self.include_mean or bool(self.quantiles)),
            node=self.stat_node,
            key="stats.include_mean",
            detail="stats.py:1447-1450. " + RAISES,
        )
        unknown_sample = [d for d in self.sample if d not in self.levels]
        if unknown_sample:
            c(
                "stats.sample_dims are tree levels",
                "unknown",
                node=self.stat_node,
                key="stats.sample_dims",
                detail=f"{', '.join(unknown_sample)} is not a tree level. A file column may hold "
                f"it. The config does not say",
            )

    @staticmethod
    def _names_problem(names: Any, weights_file: Any) -> str | None:
        """The first rule that ``stats.model_weight_names`` breaks (montecarlo.py:546-570)."""
        if not isinstance(names, dict):
            return "stats.model_weight_names is not a table of member name to row name"
        if names and weights_file is None:
            return (
                "stats.model_weight_names declares rows of a file and stats.model_weights "
                "names none"
            )
        for member, row in names.items():
            if not member or not isinstance(row, str) or not row:
                return f"{text(member)} = {text(row)} leaves one name empty"
        rows: dict[str, list[str]] = {}
        for member, row in names.items():
            rows.setdefault(row, []).append(member)
        shared = [(row, members) for row, members in rows.items() if len(members) > 1]
        if shared:
            row, members = shared[0]
            return f"the row {text(row)} is declared for {', '.join(members)}"
        return None

    def _check_years(self, per_year: bool, has_windows: bool) -> None:
        """The rules of per_year and stats.years (montecarlo.py:591-618)."""
        c = self.plan.check
        years = self.stats.get("years")
        if per_year:
            c(
                "per_year has no stats.windows and no warming levels",
                status_of(not has_windows and self.warming is None),
                node=self.time_op,
                key="stats.windows" if has_windows else "stats.warming_levels",
                detail="per_year keeps every year. Windows or warming levels would be a second "
                "time reduction. Raises (message at montecarlo.py:601-612)",
            )
            pair = isinstance(years, list) and len(years) == 2
            c(
                "per_year has stats.years [first, last]",
                status_of(pair),
                node=self.time_op,
                key="stats.years",
                detail="Raises without it (message at montecarlo.py:591-595)",
            )
            if isinstance(years, list) and pair and all(_number(y) for y in years):
                c(
                    "stats.years first is not after last",
                    status_of(years[0] <= years[1]),
                    node=self.time_op,
                    key="stats.years",
                    detail=f"years {text(years)}. Raises when years[0] > years[1] (message at "
                    f"montecarlo.py:596-600)",
                )
        elif years is not None:
            c(
                "stats.years only with per_year",
                "fail",
                node=self.time_op,
                key="stats.years",
                detail="stats.years is set and time_reduction is not per_year. Raises (message "
                "at montecarlo.py:614-618)",
            )

    def _check_warming(self, weights_file: Any) -> None:
        c = self.plan.check
        w = self.warming or {}
        missing = [k for k in WARMING_REQUIRED if k not in w]
        periods = w.get("periods")
        if not (isinstance(periods, list) and periods):
            missing += [] if "periods" in missing else ["periods"]
        c(
            "[stats.warming_levels] sets every key that decides a level",
            status_of(not missing),
            node="warming",
            key=f"stats.warming_levels.{missing[0]}" if missing else "stats.warming_levels",
            detail=(f"missing: {', '.join(missing)}. " if missing else "")
            + "Nothing that decides a level has a default. Field required: "
            + PYDANTIC,
        )
        c(
            "warming levels without model weights",
            status_of(weights_file is None),
            node="warming",
            key="stats.model_weights",
            detail="…Model weights are made for a whole ensemble…",
        )
        members = _strings(w.get("member")) or []
        outside = [m for m in members if m not in self.sample or m not in self.levels]
        c(
            "each warming member is in stats.sample_dims and in tree.levels",
            status_of(not outside),
            node="warming",
            key="stats.warming_levels.member",
            detail="montecarlo.py:640-648, 775-786. " + RAISES,
        )
        c(
            "warming levels have [weights]",
            status_of(self.has_weights),
            node="warming",
            key="stats.warming_levels",
            detail="montecarlo.py:739-744. " + RAISES,
        )
        half = w.get("half_width")
        if half is not None:
            c(
                "half_width is greater than 0",
                status_of(_number(half) and half > 0),
                node="warming",
                key="stats.warming_levels.half_width",
                detail=PYDANTIC,
            )

    def _check_stage(self) -> None:
        """What the stage of the call file needs (montecarlo.py:1687-1744). Stage all needs
        nothing more than the checks above."""
        if self.stage == "all":
            return
        c = self.plan.check
        problems: list[str] = []
        if not self.has_weights:
            problems.append(f"stage {self.stage} needs [weights]")
        if self.stage == "aggregate" and self.output.get("write_leaves") is not True:
            problems.append("stage aggregate needs output.write_leaves = true")
        if self.stage == "reduce" and self.output.get("write_reduced") is True:
            problems.append("stage reduce cannot write the reduced file")
        c(
            f"the config allows stage {self.stage}",
            status_of(not problems),
            node="leaves",
            key="output.write_leaves" if self.stage == "aggregate" else "output.write_reduced",
            detail=(f"{'. '.join(problems)}. " if problems else "")
            + "The stage is an argument of cilreg pipeline and not a key "
            + "(montecarlo.py:3352-3359). Rules at montecarlo.py:1715-1744",
        )

    def _check_refusals(self) -> None:
        """The refusals of the library, stated as checks. They are facts of the data and
        of the run, so the plan states them and does not test them."""
        c = self.plan.check
        c(
            "statistics handed back as input are refused",
            "ok",
            node="leaves",
            key=None,
            detail="A leaf, a sibling, an apply input, window means and pooled statistics that "
            "hold statistics raise at every read (statistics_input.py:27-63; "
            "montecarlo.py:2961-2974; stats.py:1433). The sign is the columns statistic, "
            "plain_median and the like",
        )
        c(
            "infinite values are refused",
            "ok",
            node=self.stat_node,
            key=None,
            detail="The run raises on an infinite value in a window or in the pooled sample, and "
            "on an infinite statistic (stats.py:1302, 1460, 1505). It is a fact of the data",
        )
        c(
            "duplicate rows are refused",
            "ok",
            node=self.stat_node,
            key=None,
            detail="The run raises when rows repeat on the identity, the time and the sample "
            "dimensions, and when an apply input repeats a source row (stats.py:1309-1318, "
            "1472-1477; apply.py:627-632). It is a fact of the data",
        )
        c(
            "a window with no rows is refused",
            "ok",
            node=self.stat_node,
            key=None,
            detail="The run raises when a window selects no rows of the data (stats.py:1337-1341; "
            "montecarlo.py:2311-2317). It is a fact of the data",
        )
        if self.stats.get("time_reduction") != "per_year":
            c(
                "a leaf with no row for a year of a window is refused",
                "ok",
                node=self.time_op,
                key="stats.warming_levels.periods" if self.warming is not None else "stats.windows",
                detail="The run raises when the rows of a leaf lack a whole year of one of its "
                "windows. A year whose row holds no value is covered"
                + (
                    ", so the mean is taken over the years with a value"
                    if self.time_op == "window_mean"
                    else ""
                )
                + ". The check is per leaf, on the years its rows hold, and "
                f"per_year skips it (montecarlo.py:2395-2408, called at "
                f"{'2318-2321' if self.blocks else '3254-3256'}). It is a fact of the data",
            )
        if self.warming is not None:
            c(
                "a warming span with no value in a year is refused",
                "ok",
                node="warming",
                key="stats.warming_levels.periods",
                detail="The run raises when a group has a value in only some years of an impact "
                "span, and a NaN counts as no value (pandas_blocks.py:899-926, called at "
                "1059-1060). The other time reductions take the mean over the years with a "
                "value. It is a fact of the data",
            )
        method = self.stats.get("quantile_method")
        c(
            "quantiles that cross are refused",
            "ok",
            node="stack" if self.plan.has("stack") else self.stat_node,  # it runs after the stack
            key=None,
            detail="The run raises when a higher quantile lies below a lower one "
            "(stats.py:916-978, called at 1506-1513)."
            + (
                " The q50 of lower_step is exempt, since it is the plain median of equal "
                "members (stats.py:928-938)."
                if method == "lower_step"
                else ""
            ),
        )

    def _check_output(self) -> None:
        c = self.plan.check
        from_leaves = self.from_leaves
        # Any time_reduction other than window_mean raises, pooled included, and so do warming
        # levels, under every stage but aggregate (montecarlo.py:1694-1714).
        not_window_mean = (
            self.warming is not None or self.stats.get("time_reduction") != "window_mean"
        )
        written = self.output.get("write_reduced") is True
        c(
            "output.write_reduced only with window_mean and no warming levels",
            status_of(not (not_window_mean and written and self.stage != "aggregate")),
            node="out",
            key="output.write_reduced",
            detail="…Set output.write_reduced = false. The reduced table holds window means, so "
            "pooled, per_year and warming levels refuse it (montecarlo.py:1694-1714)",
        )
        c(
            "statistics from leaf files have output.write_leaves under stage all",
            status_of(
                not (
                    self.stage == "all"
                    and from_leaves
                    and self.output.get("write_leaves") is not True
                )
            ),
            node="leaves",
            key="output.write_leaves",
            detail="… so stage 'all' needs output.write_leaves = true (montecarlo.py:1728-1732)",
        )
        self._check_stage()
        memory = self.rec.value("reduce.pandas.memory_gb")
        per_block = self.rec.value("reduce.pandas.targets_per_block")
        budget = (_number(memory) and memory > 0) or (_integer(per_block) and per_block >= 1)
        c(
            "statistics from leaf files have a memory budget",
            status_of(not self.blocks or bool(budget)),
            node=self.stat_node,
            key="reduce.pandas.targets_per_block"
            if _integer(per_block)
            else "reduce.pandas.memory_gb",
            detail="reducing leaves by blocks needs a memory budget, memory_gb or "
            "targets_per_block, and either is enough. It is needed under stage all when the "
            "statistics come from the leaf files, and under stage reduce for any time "
            "reduction. "
            + (
                "Raises in a dry run too, in describe, before the dry-run return "
                "(montecarlo.py:2595-2597 before 2599; pandas_blocks.py:214-224, 277-278)"
                if self.stage == "reduce"
                else "Raises before pass 1, also in a dry run (pandas_blocks.py:214-221; "
                "montecarlo.py:1144-1149, 2423-2429)"
            ),
        )
        self._check_refusals()
        workers = self.rec.value("run.n_workers", 1)
        c(
            "run.n_workers is an integer of at least 1",
            status_of(isinstance(workers, int) and not isinstance(workers, bool) and workers >= 1),
            node="leaves",
            key="run.n_workers",
            detail=PYDANTIC,
        )
        if self.output.get("stem") is None:
            c(
                "no other run writes the default stem in output.dir",
                "warn",
                node="out",
                key="output.stem",
                detail=f"output.stem is the default, statistics. Every run that keeps it in "
                f"{self.output.get('dir', '?')} overwrites the others' statistics. No guard "
                f"was found",
            )
        else:
            c(
                f"no other run writes {self.output.get('dir', '?')}/{self.stem}.parquet",
                "unknown",
                node="out",
                key="output.stem",
                detail="needs the other configs. Compare output.dir and output.stem across runs: "
                "equal pairs overwrite each other's statistics. No guard was found",
            )
        if self.output.get("write_leaves") is True:
            c(
                "no other stem in output.dir writes the same leaves",
                "unknown",
                node="leaves",
                key="output.leaves_stem",
                detail="needs the other configs. Leaf paths do not hold the stem. Two stems in one "
                "output.dir with the same tree and filename raise '… belong to the leaves of "
                "output stem …'. Compare output.dir, tree.root and tree.filename across runs",
            )

    # ------------------------------------------------------------ checks with files

    def _check_files(self) -> None:
        self._check_leaves_exist()
        if self.has_weights:
            self._check_manifest()
        if isinstance(self.stats.get("model_weights"), str):
            self._check_smme()
        if self.warming is not None:
            self._check_gmst()
        if self.kind == "extensive" and self.format == "netcdf":
            self._check_units()
        c = self.plan.check
        node = MEMBER[self.kind] if self.kind else "leaves"
        c(
            "every source unit of the leaves has a row in the weights",
            "unknown",
            node=node,
            key="data.region_labels" if self.format == "netcdf" else "weights.dir",
            detail="reads the region labels of the leaves and the source keys of the weights, "
            "which are data values. A plan does not. Message: source coverage: N unmatched "
            "source units…",
        )

    def _root(self) -> tuple[Path | None, str]:
        root = self.tree.get("root")
        if not isinstance(root, str):
            return None, "tree.root is not set"
        base = local(root, self.base)
        if base is None:
            return None, f"tree.root {root} is a URI. A plan reads local files only"
        if not base.is_dir():
            return None, f"tree.root {root} is not reachable from here"
        return base, ""

    def _check_leaves_exist(self) -> None:
        c = self.plan.check
        label = "every declared leaf and sibling exists"
        detail = "pipeline: N of M declared leaves are missing on disk…"
        if not self.inspect:
            c(label, "unknown", node="tree", key="tree.root", detail=NOT_READ)
            return
        root, reason = self._root()
        if root is None or self.leaves is None:
            c(
                label,
                "unknown",
                node="tree",
                key="tree.root",
                detail=reason or "the leaves are not declared",
            )
            return
        names = [self.leaf_file]
        if isinstance(self.tree.get("subtract_filename"), str):
            names.append(str(self.tree["subtract_filename"]))
        missing = 0
        for combo in self.leaves:
            folder = root.joinpath(*combo)
            if not all((folder / name).exists() for name in names):
                missing += 1
        total = len(self.leaves)
        c(
            label,
            status_of(missing == 0),
            node="tree",
            key="tree.root",
            detail=f"pipeline: {missing} of {total} declared leaves are missing on disk…"
            if missing
            else f"all {total} declared leaves are on disk. Message otherwise: {detail}",
        )

    def _check_manifest(self) -> None:
        c = self.plan.check
        m = self.manifest
        why = self.manifest_reason or NOT_READ
        member = MEMBER[self.kind] if self.kind else None
        rows: list[tuple[str, str | None, str, str, Any]] = []

        need = NEEDS.get(str(self.kind))
        found = None if m is None else m.get("normalization", "per_destination")
        rows.append(
            (
                f"kind '{self.kind}' needs {need} weights"
                if need
                else "kind needs its normalization",
                member,
                "data.kind",
                f"weights normalization mismatch: artifact records {found} …",
                None if m is None or need is None else found == need,
            )
        )
        roles = [] if m is None else [r for r in MANIFEST_ROLES if not m.get(r)]
        rows.append(
            (
                "the manifest records id_fields, source_key_columns and weight_names",
                "wts",
                "weights.dir",
                f"weights manifest at … does not record {', '.join(roles)}"
                if roles
                else "weights manifest at … does not record …",
                None if m is None else not roles,
            )
        )
        version = None if m is None else m.get("source_version")
        rows.append(
            (
                "the artifact records a source geometry version",
                "wts",
                "weights.dir",
                "weights artifact records no source geometry version…",
                None if m is None else version is not None,
            )
        )
        rows.append(
            (
                "data.version equals the artifact source_version",
                "tree",
                "data.version",
                f"geometry version mismatch: data.version {text(self.dat.get('version', '?'))}, "
                f"artifact {text(version)} …",
                None if m is None or version is None else self.dat.get("version") == version,
            )
        )
        names = None if m is None else m.get("weight_names")
        weight = self.weights.get("weight")
        rows.append(
            (
                f"weight '{weight}' is in the artifact",
                "wts",
                "weights.weight",
                f"weight {text(weight)} is not in this artifact…",
                None if m is None or not isinstance(names, list) else weight in names,
            )
        )
        coverage = None if m is None else m.get("partial_coverage")
        count = coverage.get("count", 0) if isinstance(coverage, dict) else 0
        rows.append(
            (
                "the artifact has no partially covered source units",
                member or "wts",
                "weights.dir",
                f"weights artifact records {text(count)} partially covered source units…",
                None if m is None else not (_number(count) and count > 0),
            )
        )
        id_fields = None if m is None else m.get("id_fields")
        taken = [lv for lv in self.levels if isinstance(id_fields, list) and lv in id_fields]
        rows.append(
            (
                "no tree level is named like an id field of the artifact",
                "tree",
                "tree.levels",
                f"tree level {taken[0]} is also …" if taken else "tree level … is also …",
                None if m is None or not isinstance(id_fields, list) else not taken,
            )
        )
        for label, node, key, message, verdict in rows:
            if verdict is None:
                detail = why if m is None else "the manifest does not record it"
                c(label, "unknown", node=node, key=key, detail=detail)
            else:
                c(label, status_of(bool(verdict)), node=node, key=key, detail=message)

    def _check_smme(self) -> None:
        """The match of the members to the rows of the SMME file (model_weights.py:50-52,
        70-88, 200-207). Exact, letter for letter, or the row declared for the member."""
        c = self.plan.check
        label = "every model value has a row in the SMME weights file"
        level = self.stats.get("model_weight_level")
        detail = f"N values of {text(level)!r} have no row in the model weights file…"
        if not self.inspect:
            c(label, "unknown", node="smme", key="stats.model_weights", detail=NOT_READ)
            if not isinstance(self.stats.get("model_weight_names"), dict):
                c(
                    "the members are spelt as the rows of the SMME file",
                    "unknown",
                    node="smme",
                    key="stats.model_weight_names",
                    detail="The library matches a member to a row letter for letter "
                    "(model_weights.py:50-52) and says the published SMME tables do not carry "
                    "the tree names as they stand (model_weights.py:9-14). Declare "
                    "stats.model_weight_names, or run with --inspect to read the table",
                )
            return
        target = local(str(self.stats["model_weights"]), self.base)
        if target is None:
            c(
                label,
                "unknown",
                node="smme",
                key="stats.model_weights",
                detail="a URI. A plan reads local files only",
            )
            return
        body, reason = read_small_text(target)
        if body is None:
            c(label, "unknown", node="smme", key="stats.model_weights", detail=reason)
            return
        reader = csv.DictReader(io.StringIO(body), delimiter="\t")
        fields = reader.fieldnames or []
        if "model" not in fields or "weight" not in fields:
            c(
                label,
                "unknown",
                node="smme",
                key="stats.model_weights",
                detail="the file has no model column or no weight column "
                "(model_weights.py:195-199)",
            )
            return
        rows = [row["model"] for row in reader if row.get("model") is not None]
        repeated = sorted({r for r in rows if rows.count(r) > 1})
        declared = self.expect.get(str(level), [])
        names = self.stats.get("model_weight_names")
        names = names if isinstance(names, dict) else {}
        missing = sorted(v for v in set(declared) if smme_row(v, names) not in set(rows))
        taken: dict[str, list[str]] = {}
        for v in dict.fromkeys(declared):
            taken.setdefault(smme_row(v, names), []).append(v)
        shared = [(row, members) for row, members in taken.items() if len(members) > 1]
        problems = []
        if repeated:
            problems.append(f"the row {repeated[0]} is in the file more than once")
        if missing:
            problems.append(f"{len(missing)} values of {text(level)!r} have no row ({missing[0]})")
        if shared:
            problems.append(f"the row {shared[0][0]} would go to {', '.join(shared[0][1])}")
        c(
            label,
            status_of(not problems),
            node="smme",
            key="stats.model_weights",
            detail=(
                "; ".join(problems) + ". A member takes the row of its own name, letter for "
                "letter, or the row declared in stats.model_weight_names. Nothing is stripped "
                "and case counts (model_weights.py:50-52, 70-88, 200-207)"
                if problems
                else f"every value of {text(level)} has a row of its own. Message otherwise: "
                f"{detail}"
            ),
        )

    def _check_gmst(self) -> None:
        c = self.plan.check
        w = self.warming or {}
        label = "every member the tree declares has a row in the GMST table"
        if not self.inspect:
            c(label, "unknown", node="gmst", key="stats.warming_levels.gmst", detail=NOT_READ)
            return
        target = (
            local(str(w.get("gmst", "")), self.base) if isinstance(w.get("gmst"), str) else None
        )
        if target is None:
            c(
                label,
                "unknown",
                node="gmst",
                key="stats.warming_levels.gmst",
                detail="stats.warming_levels.gmst is not a local path",
            )
            return
        body, reason = read_small_text(target)
        if body is None:
            c(label, "unknown", node="gmst", key="stats.warming_levels.gmst", detail=reason)
            return
        members = _strings(w.get("member")) or []
        sep = w.get("sep", ",") if isinstance(w.get("sep", ","), str) else ","
        reader = csv.DictReader(io.StringIO(body), delimiter=sep[:1] or ",")
        fields = reader.fieldnames or []
        # Every declared member needs a row, whatever join says: join filters members by
        # value and does not map columns (montecarlo.py:381-397,
        # cil_regionalization/warming_levels.py:368-402).
        if not members or not set(members) <= set(fields):
            c(
                label,
                "unknown",
                node="gmst",
                key="stats.warming_levels.member",
                detail="the table has no column for each member. The columns are named by "
                "stats.warming_levels.member",
            )
            return
        rows = {tuple(row[m] for m in members) for row in reader}
        index = [self.levels.index(m) for m in members]
        declared = {tuple(combo[i] for i in index) for combo in self.leaves or []}
        missing = declared - rows
        c(
            label,
            status_of(not missing),
            node="gmst",
            key="stats.warming_levels.gmst",
            detail=f"{len(missing)} of the {len(declared)} members the tree declares have no row "
            f"in the temperature table…"
            if missing
            else f"all {len(declared)} members have rows. Every declared member needs one, "
            f"whatever join says (montecarlo.py:381-397)",
        )

    def _check_units(self) -> None:
        c = self.plan.check
        label = "an extensive value has no % units"
        detail = "… has units …, a ratio…"
        if not self.inspect:
            c(label, "unknown", node="apply", key="data.kind", detail=NOT_READ)
            return
        root, reason = self._root()
        first = None
        if root is not None:
            first = next(
                (
                    root.joinpath(*combo) / self.leaf_file
                    for combo in self.leaves or []
                    if (root.joinpath(*combo) / self.leaf_file).is_file()
                ),
                None,
            )
        if first is None:
            c(
                label,
                "unknown",
                node="apply",
                key="data.kind",
                detail=reason or "no leaf file is reachable",
            )
            return
        units, why = _units(first, self.value_col)
        if why:
            c(label, "unknown", node="apply", key="data.kind", detail=why)
            return
        bad = units is not None and "%" in units
        c(
            label,
            status_of(not bad),
            node="apply",
            key="data.kind",
            detail=(
                f"{first.name} has units {units}, a ratio…"
                if bad
                else f"units {units} in {first.name}. Message otherwise: {detail}"
            )
            + " Read in the first reachable leaf only",
        )


def _span(value: Any) -> bool:
    """True for a span [first, last] of whole years with first <= last."""
    return (
        isinstance(value, list)
        and len(value) == 2
        and all(_integer(v) for v in value)
        and value[0] <= value[1]
    )


def _windows_problem(windows: list[tuple[Any, Any]]) -> str | None:
    """The first window with lo > hi or a repeated label, or None (stats.py:1292-1297)."""
    seen: set[str] = set()
    for lo, hi in windows:
        if _number(lo) and _number(hi) and lo > hi:
            return f"window {text(lo)}-{text(hi)} has lo > hi"
        label = f"{text(lo)}-{text(hi)}" if lo != hi else text(lo)
        if label in seen:
            return f"label {label} is repeated"
        seen.add(label)
    return None


def smme_row(member: str, names: dict[str, Any] | None = None) -> str:
    """The row of the SMME file a member takes: the row declared for it, else its own name.

    The match is exact. Nothing is stripped or folded: ``surrogate_`` and ``*`` are ordinary
    characters and case counts (cil_regionalization/model_weights.py:50-52).
    """
    row = (names or {}).get(member, member)
    return row if isinstance(row, str) else member


def _units(path: Path, variable: str) -> tuple[str | None, str]:
    """Units of one variable from a NetCDF header, through okasa.data. Values are not read."""
    try:
        from okasa.data import open as open_data
    except ImportError as error:
        return None, f"reading a NetCDF header: {error}"
    try:
        info = open_data(path, format="netcdf").describe()
    except Exception as error:  # a header that cannot be read is an unknown, not a crash
        return None, f"{path.name} could not be read: {error}"
    for item in info.get("variables", []):
        if item.get("name") == variable:
            return item.get("units"), ""
    return None, f"{path.name} has no variable {variable}"
