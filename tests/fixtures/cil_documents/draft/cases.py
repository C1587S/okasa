"""Hand-written draft cases of the cil_regionalization contract. Synthetic data only.

Each case is one manifest, written by hand as a Python dict, in the order the library takes its
steps at commit 70c4ab5 (the methods trace of that commit). The values are synthetic. The library
does not write this document yet. `CITES` gives, for each case, a `file:line` at 70c4ab5 for every
op and for every field. A field the library does not write today is cited as `contract-only`,
with the nearest library line when there is one.

A step reads the step before it when it consumes its rows. A guard passes its rows on, so the step
after a guard reads the guard. A step that only plans or summarises (plan_blocks, target_coverage,
split_targets) reads what it needs and nothing reads it. Every step has an id that does not
depend on its position. `order_constraints` names, by id, each pair of steps whose order must
stay, with the property that forces it. A pair with no entry is not stated.

Regenerate the files with `uv run python -m tests.fixtures.cil_documents.draft.build`.
"""

from __future__ import annotations

import copy
import hashlib
from typing import Any

ROOT = "/synthetic/cil"
COMMIT = "70c4ab5"
LIBRARY = "cil_regionalization"

_FILES = {
    "mc": "cil_regionalization/pipelines/montecarlo.py",
    "pb": "cil_regionalization/reduce/pandas_blocks.py",
    "rb": "cil_regionalization/reduce/base.py",
    "stats": "cil_regionalization/stats.py",
    "apply": "cil_regionalization/apply.py",
    "leaves": "cil_regionalization/leaves.py",
    "joins": "cil_regionalization/joins.py",
    "steps": "cil_regionalization/steps.py",
    "wl": "cil_regionalization/warming_levels.py",
    "si": "cil_regionalization/statistics_input.py",
    "man": "cil_regionalization/manifest.py",
    "mw": "cil_regionalization/model_weights.py",
    "gstat": "docs/guide/statistics.md",
    "gpipe": "docs/guide/pipeline.md",
}

CONTRACT_ONLY = "contract-only"


def cite(text: str) -> list[str]:
    """Expand ``mc:3133 pb:1040-1053`` into ``file:line`` strings."""
    out = []
    for token in text.split():
        key, _, lines = token.partition(":")
        out.append(f"{_FILES[key]}:{lines}")
    return out


def digest(label: str) -> str:
    """A synthetic SHA-256: the hash of a label, so every build gives the same bytes."""
    return hashlib.sha256(f"synthetic:{label}".encode()).hexdigest()


S = ["hierid"]
A = ["ISO", "ID_1"]
LEVELS = ["batch", "rcp", "gcm", "iam", "ssp"]
KEPT = ["batch", "rcp", "iam", "ssp"]
ORD = ["target_ordinal"]
AGG = ("aggregate", "leaf")
AGG_RUN = ("aggregate", "run")
RED_RUN = ("reduce", "run")
RED_BLOCK = ("reduce", "block")
WINDOWS = [[2040.0, 2059.0], [2080.0, 2099.0]]
QUANTILES = [0.05, 0.5, 0.95]
FILENAME = "mortality_damages_IR_batch.nc4"
SIBLING = "mortality_damages_IR_batch-histclim.nc4"
PATTERN = "{batch}/{rcp}/{gcm}/{iam}/{ssp}/"
STATEMENT = (
    "A year whose row is there but holds no value drops out of that draw's mean, "
    "and nothing records it."
)
STATS_CITE = "stats:1484-1495 stats:528-687"
LABELS = ["mean", "q05", "q50", "q95"]


#: Kinds of step that change values. A step of another kind, or of PRESERVING, does not.
TRANSFORMING = frozenset({"map", "contract", "reduce"})
#: Why a quantile keeps its order against the step it names.
QUANTILE = "A quantile is not linear in the pooled draws, so it does not commute with {}."
#: Why a statistic comes after the warming levels.
LEVELS_FIRST = (
    "The warming levels choose the draws each statistic pools, so the statistic comes after them."
)
QUANTILE_CITE = "gpipe:16-28 gstat:10-15"

#: Steps that keep every value as it is: linear, as the contract page says.
PRESERVING = frozenset(
    {
        "label_levels",
        "attach_model_weight",
        "stack_statistics",
        "attach_target_ids",
        "order_rows",
        "split_warming_label",
        "pool_leaves",
        "pool_blocks",
        "label_years",
    }
)


class Run:
    """The steps of one case, with the citation of each."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        self.numbers: dict[str, int] = {}
        self.counts: dict[str, int] = {}
        self.cites: dict[str, list[str]] = {}
        self.constraints: list[tuple[str, str, str]] = []
        self.pair_cites: dict[str, list[str]] = {}

    def add(
        self,
        op: str,
        kind: str,
        *,
        at: tuple[str, str],
        dims: tuple[list[str], list[str]],
        cites: str,
        reads: tuple[str, ...] = (),
        keys: tuple[str, ...] = (),
        params: dict[str, Any] | None = None,
        inputs: tuple[str, ...] = (),
        outputs: tuple[str, ...] = (),
        linear: bool | None = None,
        rows: tuple[int, int] | None = None,
    ) -> str:
        """Add a step and return its id (``op``, then ``op.2`` for a second one)."""
        if op in PRESERVING:
            linear = True
        n = len(self.rows) + 1
        count = self.counts[op] = self.counts.get(op, 0) + 1
        sid = op if count == 1 else f"{op}.{count}"
        self.numbers[sid] = n
        self.cites[sid] = cite(cites)
        self.rows.append(
            {
                "n": n,
                "id": sid,
                "op": op,
                "kind": kind,
                "transforms": kind in TRANSFORMING and op not in PRESERVING,
                "linear": linear,
                "pass": at[0],
                "unit": at[1],
                "keys": list(keys),
                "params": params or {},
                "dims_in": dims[0],
                "dims_out": dims[1],
                "reads": self._spine(reads),
                "inputs": list(inputs),
                "outputs": list(outputs),
                "rows": rows,
            }
        )
        return sid

    def _spine(self, reads: tuple[str, ...]) -> list[int]:
        """No step reads a check: it reads what the check read, recursively."""
        found: list[int] = []
        for name in reads:
            row = self.rows[self.numbers[name] - 1]
            for n in row["reads"] if row["kind"] == "check" else [row["n"]]:
                if n not in found:
                    found.append(n)
        return found

    def order(self, before: str, after: str, reason: str, cites: str) -> None:
        """State that ``before`` runs before ``after`` and must stay so, with a citation."""
        self.constraints.append((before, after, reason))
        self.pair_cites[f"{after}>{before}"] = cite(cites)

    def quantile_order(self, partners: dict[str, str], cites: str = QUANTILE_CITE) -> None:
        """The quantile keeps its order against each partner present, named by its words."""
        for before, words in partners.items():
            self.order(before, "sample_quantiles", QUANTILE.format(words), cites)

    def steps(self) -> list[dict[str, Any]]:
        """The steps as the schema names them."""
        out = []
        for row in self.rows:
            step = {k: row[k] for k in ("n", "id", "op", "kind", "transforms", "linear")}
            for name in ("pass", "unit", "keys", "params", "dims_in", "dims_out", "reads"):
                step[name] = row[name]
            step["inputs"] = row["inputs"]
            step["outputs"] = row["outputs"]
            if row["rows"] is not None:
                step["rows_in"], step["rows_out"] = row["rows"]
            out.append(step)
        return out

    def order_constraints(self) -> list[dict[str, str]]:
        """The stated pairs whose steps are in the run, by the position of after, then before."""
        found = [
            (self.numbers[after], self.numbers[before], before, after, reason)
            for before, after, reason in self.constraints
            if before in self.numbers and after in self.numbers
        ]
        return [
            {"before": before, "after": after, "reason": reason}
            for _, _, before, after, reason in sorted(found)
        ]


# --- the config, the inputs and the outputs ----------------------------------------------------


def validated(**stats: Any) -> dict[str, Any]:
    """The validated config as the library's model would dump it. Synthetic values."""
    config: dict[str, Any] = {
        "weights": {"dir": "weights/adm1_per_source", "weight": "pop"},
        "tree": {
            "root": "montecarlo",
            "levels": LEVELS,
            "filename": FILENAME,
            "expect": {
                "batch": ["batch0"],
                "rcp": ["rcp85"],
                "gcm": ["CCSM4", "MIROC5", "NorESM1-M"],
                "iam": ["low"],
                "ssp": ["SSP3"],
            },
        },
        "data": {
            "format": "netcdf",
            "region_dim": "region",
            "value_col": "total_damages",
            "kind": "extensive",
            "version": "world-combo-201710",
        },
        "stats": {
            "sample_dims": ["gcm"],
            "time_col": "year",
            "windows": WINDOWS,
            "quantiles": QUANTILES,
            "include_mean": True,
            "include_n_members": False,
            "quantile_method": "inverted_cdf",
            "summation": "exact",
            "time_reduction": "window_mean",
        },
        "output": {"dir": "pipeline_out", "write_leaves": False, "write_reduced": False},
        "run": {"n_workers": 3},
    }
    config["stats"].update(stats)
    return config


def blocks_config(**stats: Any) -> dict[str, Any]:
    """The config of a run that writes leaves and reduces them by blocks."""
    config = validated(**stats)
    config["output"].update({"write_leaves": True, "leaves_stem": "leaves"})
    config["reduce"] = {"pandas": {"memory_gb": 8.0}}
    return config


def model_weight_config(config: dict[str, Any]) -> dict[str, Any]:
    """Add the SMME model weights to a config."""
    config["stats"].update({"model_weights": "model_weights/smme.csv", "model_weight_level": "gcm"})
    return config


def tree_input(*, produced: bool = True, pattern: str = FILENAME) -> dict[str, Any]:
    """The input of role tree."""
    item: dict[str, Any] = {
        "id": "tree",
        "role": "tree",
        "path": "montecarlo",
        "pattern": PATTERN + pattern,
        "format": "netcdf",
    }
    if produced:
        item["produced_by"] = [
            {
                "title": "Projection run",
                "by": "synthetic upstream model",
                "note": "Declared by the user. The library records no producer.",
            }
        ]
    return item


def sibling_input() -> dict[str, Any]:
    """The input of role sibling: the histclim files beside the leaves."""
    item = tree_input(pattern=SIBLING)
    item.update({"id": "sibling", "role": "sibling"})
    return item


def weights_input() -> dict[str, Any]:
    """The input of role weights, a folder."""
    return {"id": "weights", "role": "weights", "path": "weights/adm1_per_source"}


def model_weights_input() -> dict[str, Any]:
    """The input of role model_weights, with the hash the library records."""
    return {
        "id": "model_weights",
        "role": "model_weights",
        "path": "model_weights/smme.csv",
        "format": "csv",
        "sha256": digest("model_weights"),
    }


_DTYPES = {
    "ISO": "string",
    "ID_1": "int64",
    "hierid": "string",
    "year": "int64",
    "warming_level": "float64",
    "n_members": "int64",
    "n_models": "int64",
    "n_bin_members": "int64",
    "n_sample": "int64",
}


def statistics_output(
    rows: int,
    *,
    key: list[str] | None = None,
    time: tuple[str, ...] = ("window",),
    counts: tuple[str, ...] = (),
    share: bool = True,
) -> dict[str, Any]:
    """The output of role statistics, with every column of the file in file order."""
    names = [*(key or A), *KEPT, *time, "statistic", "total_damages", "plain_median", *counts]
    if share:
        names.append("weight_share")
    kinds = {"total_damages": "float64", "plain_median": "bool", "weight_share": "float64"}
    return {
        "id": "statistics",
        "role": "statistics",
        "path": "pipeline_out/statistics.parquet",
        "format": "parquet",
        "columns": [{"name": n, "dtype": kinds.get(n) or _DTYPES.get(n, "string")} for n in names],
        "rows": rows,
        "sha256": digest("statistics"),
    }


def leaf_outputs() -> list[dict[str, Any]]:
    """The leaf files and their document, written by an aggregate pass."""
    return [
        {
            "id": "leaves",
            "role": "leaves",
            "path": "pipeline_out/leaves",
            "format": "parquet",
            "columns": [
                {"name": "target_ordinal", "dtype": "int32"},
                {"name": "ISO", "dtype": "string"},
                {"name": "ID_1", "dtype": "int64"},
                {"name": "year", "dtype": "int64"},
                {"name": "total_damages", "dtype": "float64"},
                {"name": "weight_share", "dtype": "float64"},
            ],
            "files": 3,
        },
        {
            "id": "leaves_manifest",
            "role": "leaves_manifest",
            "path": "pipeline_out/leaves.manifest.json",
            "format": "json",
            "sha256": digest("leaves_manifest"),
        },
    ]


AGGREGATE_PASS = {
    "name": "aggregate",
    "n_workers": 3,
    "started": "2026-03-02T10:00:06Z",
    "ended": "2026-03-02T10:19:40Z",
    "peak_worker_bytes": 161000000,
}
REDUCE_PASS = {"name": "reduce", "started": "2026-03-02T10:19:41Z", "ended": "2026-03-02T10:20:30Z"}
BLOCKS_PASS = {
    "name": "reduce",
    "n_workers": 3,
    "started": "2026-03-02T10:19:41Z",
    "ended": "2026-03-02T10:23:10Z",
    "peak_worker_bytes": 830000000,
    "blocks": 4,
}


# --- steps shared by the paths -----------------------------------------------------------------


def read_leaf(run: Run, *, region: str = "data.region_dim") -> str:
    """Steps 1 and 2 of every path: read a leaf, then refuse statistics in it."""
    first = run.add(
        "read_leaf",
        "read",
        at=AGG,
        dims=([], [*S, "year"]),
        cites="mc:3133 mc:2961-3013 mc:1046-1078",
        keys=(
            "tree.root",
            "tree.levels",
            "tree.expect",
            "tree.filename",
            "data.format",
            "data.value_col",
            region,
        ),
        params={"format": "netcdf", "variables": ["total_damages"]},
        inputs=("tree",),
    )
    return run.add(
        "refuse_statistics",
        "check",
        at=AGG,
        dims=([*S, "year"], [*S, "year"]),
        cites="mc:2973 si:27-63",
        reads=(first,),
    )


def sibling_and_subtract(run: Run, checked: str) -> str:
    """The sibling is read, checked, and subtracted from the leaf (mc:3134-3142)."""
    sibling = run.add(
        "read_sibling",
        "read",
        at=AGG,
        dims=([], [*S, "year"]),
        cites="mc:3033 mc:3016-3075 mc:1054-1058",
        keys=("tree.subtract_filename",),
        params={"filename": SIBLING},
        inputs=("sibling",),
    )
    checked_sibling = run.add(
        "refuse_statistics",
        "check",
        at=AGG,
        dims=([*S, "year"], [*S, "year"]),
        cites="mc:2973 si:27-63",
        reads=(sibling,),
    )
    return run.add(
        "subtract",
        "map",
        at=AGG,
        dims=([*S, "year"], [*S, "year"]),
        cites="mc:3134-3142 mc:3016-3075 mc:1054-1058",
        keys=("tree.subtract_filename",),
        params={"dtype": "float64"},
        reads=(checked, checked_sibling),
        linear=True,
    )


def apply_weights(run: Run, after: str, *, rows: tuple[int, int] = (135000, 8100)) -> str:
    """Extensive weights: sources into targets, with the share carried on every row."""
    return run.add(
        "apply_weights",
        "contract",
        at=AGG,
        dims=([*S, "year"], [*A, "year"]),
        cites="mc:3191-3202 apply:522-783 apply:634-635 apply:699-704 mc:3298-3299",
        keys=("weights.weight", "weights.dir", "data.kind", "data.version"),
        params={"kind": "extensive", "weight": "pop", "basis": "pop_raw"},
        inputs=("weights",),
        reads=(after,),
        linear=True,
        rows=rows,
    )


def write_leaf(run: Run, after: str) -> str:
    """The leaf file keeps every year and the share, with the ordinal in place of the ids."""
    return run.add(
        "write_leaf",
        "write",
        at=AGG,
        dims=([*A, "year"], [*ORD, *A, "year"]),
        cites="mc:3216-3233 leaves:390-518 leaves:395-445 mc:1059-1071",
        keys=("output.write_leaves", "output.dir", "output.leaves_stem"),
        params={"targets_per_row_group": 128},
        reads=(after,),
        outputs=("leaves",),
    )


def close_pass_one(run: Run, after: str) -> str:
    """The parent summarises the targets the leaves left out, then finishes the leaves document."""
    split = run.add(
        "split_targets",
        "reduce",
        at=AGG_RUN,
        dims=([*A, "year"], A),
        cites="mc:1337 mc:1540-1578 mc:1573-1578",
        reads=(after,),
    )
    return run.add(
        "write_leaves_manifest",
        "write",
        at=AGG_RUN,
        dims=(A, A),
        cites="mc:1339 mc:2083-2142 mc:2037-2073",
        keys=("output.dir", "output.leaves_stem"),
        reads=(split,),
        outputs=("leaves_manifest",),
    )


def window_flow(
    run: Run, after: str, *, key: list[str], model_weights: bool, rows: tuple[int, int]
) -> str:
    """The window means of the stage-all path, then the levels and the pool (A.1 steps 6 to 10)."""
    short = run.add(
        "refuse_short_window",
        "check",
        at=AGG,
        dims=([*key, "year"], [*key, "year"]),
        cites="mc:3254-3256 mc:2395-2408",
        keys=("stats.windows", "stats.time_col"),
        params={"windows": WINDOWS, "time_col": "year"},
        reads=(after,),
    )
    mean = run.add(
        "window_mean",
        "contract",
        at=AGG,
        dims=([*key, "year"], [*key, "window"]),
        cites="mc:3266-3272 stats:1243-1384 stats:1183-1186 mc:3300",
        keys=("stats.windows", "stats.time_col", "stats.summation"),
        params={"windows": WINDOWS, "summation": "exact"},
        reads=(short,),
        linear=True,
        rows=rows,
    )
    labelled = run.add(
        "label_levels",
        "label",
        at=AGG,
        dims=([*key, "window"], [*key, *LEVELS, "window"]),
        cites="mc:3263-3274 mc:2798-2805",
        keys=("tree.levels",),
        params={"levels": LEVELS},
        reads=(mean,),
    )
    if model_weights:
        labelled = run.add(
            "attach_model_weight",
            "join",
            at=AGG,
            dims=([*key, *LEVELS, "window"], [*key, *LEVELS, "window"]),
            cites="mc:3288-3293 mc:1182 mc:1647-1661",
            keys=("stats.model_weights", "stats.model_weight_level", "stats.model_weight_names"),
            params={"level": "gcm"},
            inputs=("model_weights",),
            reads=(labelled,),
        )
    return run.add(
        "pool_leaves",
        "stack",
        at=RED_RUN,
        dims=([*key, *LEVELS, "window"], [*key, *LEVELS, "window"]),
        cites="mc:1376",
        reads=(labelled,),
        linear=True,
    )


def statistics(
    run: Run,
    pooled: str,
    *,
    full: list[str],
    drop: tuple[str, ...],
    at: tuple[str, str],
    cites: str,
    weighted: bool,
    shares: bool = True,
    counts: tuple[str, ...] | None = None,
    forced: bool = False,
    after: tuple[tuple[str, ...], str] | None = None,
) -> str:
    """The mean and the quantiles, stacked, then the counts, the share and the checks."""
    out = [d for d in full if d not in drop] + ["statistic"]
    mean = run.add(
        "sample_mean",
        "reduce",
        at=at,
        dims=(full, out),
        cites=cites,
        keys=("stats.sample_dims", "stats.include_mean", "stats.summation"),
        params={"sample_dims": list(drop), "summation": "exact", "weighted": weighted},
        reads=(pooled,),
        linear=True,
    )
    quantiles = run.add(
        "sample_quantiles",
        "reduce",
        at=at,
        dims=(full, out),
        cites=cites,
        keys=("stats.quantiles", "stats.sample_dims", "stats.quantile_method", "stats.summation"),
        params={
            "quantiles": QUANTILES,
            "method": "inverted_cdf",
            "sample_dims": list(drop),
            "weighted": weighted,
        },
        reads=(pooled,),
        linear=False,
    )
    last = run.add(
        "stack_statistics",
        "stack",
        at=at,
        dims=(out, out),
        cites="stats:1497-1498 stats:541 stats:676-687",
        params={"labels": LABELS},
        reads=(mean, quantiles),
    )
    if counts:
        last = run.add(
            "count_members",
            "reduce",
            at=at,
            dims=(out, out),
            cites="mc:2381-2384 mc:2388 stats:1499-1500 pb:863-884",
            keys=(
                "stats.warming_levels.levels" if forced else "stats.include_n_members",
                "stats.model_dims",
            ),
            params={"adds": list(counts)},
            reads=(last,),
        )
    if shares:
        last = run.add(
            "weight_share",
            "reduce",
            at=at,
            dims=(full, out),
            cites="stats:1501-1502 stats:1146-1169 stats:1155-1169 stats:1461-1467",
            reads=(pooled, last),
            linear=False,
        )
    infinite = run.add(
        "refuse_infinite",
        "check",
        at=at,
        dims=(out, out),
        cites="stats:1505-1513 stats:888-913",
        keys=("stats.quantile_method",),
        params={"method": "inverted_cdf"},
        reads=(last,),
    )
    checked = run.add(
        "check_quantile_order",
        "check",
        at=at,
        dims=(out, out),
        cites="stats:1505-1513 stats:916-978",
        keys=("stats.quantiles",),
        params={"quantiles": QUANTILES},
        reads=(infinite,),
    )
    if after is None:
        return checked
    names, lines = after
    return run.add(
        "count_members",
        "join",
        at=at,
        dims=(out, out),
        cites=lines,
        keys=("stats.include_n_members",),
        params={"adds": list(names)},
        reads=(checked,),
    )


def write_out(
    run: Run,
    after: str,
    *,
    dims: list[str],
    targets: list[str] | None,
    cites_cov: str,
    cites_order: str,
    cites_write: str,
    cov_reads: tuple[str, ...] = ("apply_weights", "weight_share"),
) -> str:
    """target_coverage (when weights ran), order_rows and the statistics file, in the parent."""
    if targets is not None:
        run.add(
            "target_coverage",
            "reduce",
            at=RED_RUN,
            dims=(dims, targets),
            cites=cites_cov,
            reads=cov_reads,
        )
    ordered = run.add(
        "order_rows",
        "order",
        at=RED_RUN,
        dims=(dims, dims),
        cites=cites_order,
        keys=("stats.quantiles", "stats.include_mean", "tree.expect", "stats.windows"),
        reads=(after,),
    )
    return run.add(
        "write_statistics",
        "write",
        at=RED_RUN,
        dims=(dims, dims),
        cites=cites_write,
        keys=("output.dir", "output.stem"),
        reads=(ordered,),
        outputs=("statistics",),
    )


def plan_blocks(run: Run, after: str) -> str:
    """The targets are cut into blocks of row groups."""
    return run.add(
        "plan_blocks",
        "order",
        at=RED_RUN,
        dims=([], []),
        cites="mc:2595-2597 pb:223-275 mc:2525-2552 rb:47-51",
        keys=("reduce.pandas.memory_gb",),
        params={"memory_gb": 8.0},
        reads=(after,),
    )


def block_tail(run: Run, last: str, *, tail: list[str]) -> str:
    """The ids go on in each block, then the blocks are pooled (B7 and P1)."""
    ids = run.add(
        "attach_target_ids",
        "relabel",
        at=RED_BLOCK,
        dims=([*ORD, *tail], [*A, *tail]),
        cites="pb:1150-1159",
        params={"id_fields": A},
        reads=(last,),
    )
    return run.add(
        "pool_blocks",
        "stack",
        at=RED_RUN,
        dims=([*A, *tail], [*A, *tail]),
        cites="pb:370-373",
        reads=(ids,),
        linear=True,
    )


# --- the document ------------------------------------------------------------------------------


def coverage(at_step: int | None = None, *, at_input: str | None = None) -> dict[str, Any]:
    """Synthetic target coverage: 33 targets, 3 left out, 2 partial, smallest share 0.62."""
    anchor = {"at_step": at_step} if at_input is None else {"at_input": at_input}
    return {
        **anchor,
        "basis": "pop_raw",
        "targets": 33,
        "left_out": [
            {"reason": "no data", "count": 2, "ids": [["SYN", 91], ["SYN", 92]]},
            {"reason": "no weight", "count": 1, "ids": [["SYN", 93]]},
        ],
        "partial": {"count": 2, "smallest": 0.62},
        # 28 whole targets, partial ones at 0.62 and 0.8, three left out, equal bases:
        # (28 + 0.62 + 0.8) / 33 = 0.8915
        "basis_behind": 0.8915,
    }


def document(
    case: str,
    *,
    stage: str,
    config: dict[str, Any],
    inputs: list[dict[str, Any]],
    outputs: list[dict[str, Any]],
    passes: list[dict[str, Any]],
    run: Run,
    leaves: dict[str, int],
    leaf_format: dict[str, int] | None = None,
    target_coverage: Any = "absent",
    refusals: list[dict[str, Any]] | None = None,
    slurm: bool = False,
) -> dict[str, Any]:
    """One manifest. The key order is the order of the schema."""
    doc: dict[str, Any] = {
        "$comment": f"contract draft fixture · {case} · cil_regionalization {COMMIT} · synthetic",
        "schema_version": "draft",
        "document": "manifest",
        "library": {"name": LIBRARY, "version": "0.5.0", "commit": COMMIT},
        "created": "2026-03-02T10:00:00Z",
        "stage": stage,
        "root": ROOT,
        "config": {
            "path": "pipeline.toml",
            "sha256": digest(f"config:{case}"),
            "validated": config,
        },
        "ops_list_version": 1,
        "include_mean": config["stats"]["include_mean"],
    }
    if leaf_format:
        doc["leaf_format"] = leaf_format
    doc["inputs"] = inputs
    doc["outputs"] = outputs
    doc["passes"] = passes
    doc["steps"] = run.steps()
    doc["order_constraints"] = run.order_constraints()
    doc["leaves"] = leaves
    if target_coverage != "absent":
        doc["target_coverage"] = target_coverage
    doc["year_coverage"] = {"recorded": False, "statement": STATEMENT}
    doc["refusals"] = refusals or []
    if slurm:
        doc["slurm"] = {"job_id": "4100001", "array_job_id": "4100000", "array_task_id": "1"}
        doc["slurm_after"] = {
            "state": "COMPLETED",
            "start": "2026-03-02T10:00:05Z",
            "end": "2026-03-02T10:20:35Z",
            "elapsed_s": 1230,
            "cpu_used_s": 2870.5,
            "max_rss_bytes": 612000000,
            "req_mem_bytes": 8000000000,
        }
    return doc


def field_cites(doc: dict[str, Any]) -> dict[str, Any]:
    """The citation of each field of ``doc``, by its dotted name. One level of nesting is named."""
    known: dict[str, Any] = {
        "$comment": CONTRACT_ONLY,
        "schema_version": CONTRACT_ONLY,
        "document": CONTRACT_ONLY,
        "library": cite("man:25-36"),
        "library.commit": CONTRACT_ONLY,
        "created": CONTRACT_ONLY,
        "stage": cite("mc:182 mc:1419-1467"),
        "root": CONTRACT_ONLY,
        "config": CONTRACT_ONLY,
        "config.validated": cite("mc:193-249 mc:249-322 mc:413-540 mc:652-692 rb:47-51"),
        "ops_list_version": CONTRACT_ONLY,
        "include_mean": cite("mc:447"),
        "leaf_format": cite("leaves:31-35 mc:2039 mc:2165-2171"),
        "inputs": cite("mc:1046-1078 mc:1419-1467"),
        "inputs.produced_by": CONTRACT_ONLY,
        "inputs.sha256": cite("mc:1419-1467 mw:164 mc:2116 joins:190-191 wl:300"),
        "inputs.document_sha256": CONTRACT_ONLY,
        "outputs": cite("mc:1409-1468 mc:3389-3390 mc:2037-2073"),
        "outputs.columns": cite("stats:693 stats:681 leaves:441-459"),
        "outputs.rows": CONTRACT_ONLY,
        "outputs.files": CONTRACT_ONLY,
        "outputs.sha256": CONTRACT_ONLY,
        "passes": cite("mc:1189-1191 mc:691 rb:51 mc:3248 mc:3308"),
        "passes.blocks": cite("pb:383-389"),
        "steps": cite("mc:1140-1468"),
        "steps.id": CONTRACT_ONLY,
        "steps.transforms": CONTRACT_ONLY,
        "order_constraints": CONTRACT_ONLY,
        "leaves": cite("mc:1419-1467 mc:2105-2124"),
        "leaves.written": cite("mc:3216-3233 mc:2105-2124"),
        "target_coverage": cite("mc:1581-1621 apply:65-68 apply:699-704"),
        "target_coverage.targets": CONTRACT_ONLY,
        "target_coverage.at_step": CONTRACT_ONLY,
        "target_coverage.at_input": CONTRACT_ONLY,
        "target_coverage.basis_behind": CONTRACT_ONLY,
        "year_coverage": cite("gstat:38-41 mc:2395-2399"),
        "refusals": CONTRACT_ONLY,
        "slurm": CONTRACT_ONLY,
        "slurm_after": CONTRACT_ONLY,
    }
    wanted: dict[str, Any] = {}
    for key, value in doc.items():
        wanted[key] = known[key]
        children = value if isinstance(value, list) else [value]
        for child in children:
            if isinstance(child, dict):
                for sub in child:
                    if f"{key}.{sub}" in known:
                        wanted[f"{key}.{sub}"] = known[f"{key}.{sub}"]
    return wanted


def finish(doc: dict[str, Any], run: Run) -> tuple[dict[str, Any], dict[str, Any]]:
    """The case and its citations."""
    doc["steps"] = run.steps()  # pairs may be stated after the document is made
    doc["order_constraints"] = run.order_constraints()
    return doc, {"ops": run.cites, "fields": field_cites(doc), "pairs": run.pair_cites}


# --- the cases ---------------------------------------------------------------------------------


def _default() -> tuple[dict[str, Any], dict[str, Any]]:
    run = Run()
    run.quantile_order({"subtract": "the subtraction of the sibling"}, "gstat:10-15")
    run.quantile_order(
        {
            "apply_weights": "the spatial sum",
            "window_mean": "the window mean",
            "pool_leaves": "the combine across runs",
        }
    )
    checked = read_leaf(run)
    diff = sibling_and_subtract(run, checked)
    weighted = apply_weights(run, diff)
    pooled = window_flow(run, weighted, key=A, model_weights=True, rows=(8100, 180))
    last = statistics(
        run,
        pooled,
        full=[*A, *LEVELS, "window"],
        drop=("gcm",),
        at=RED_RUN,
        cites="mc:1379-1390 " + STATS_CITE,
        weighted=True,
    )
    tail = [*A, *KEPT, "window", "statistic"]
    write_out(
        run,
        last,
        dims=tail,
        targets=A,
        cites_cov="mc:1398-1405 mc:1581-1621",
        cites_order="mc:1406 mc:2808-2881",
        cites_write="mc:1409-1468",
    )
    config = model_weight_config(validated())
    config["tree"]["subtract_filename"] = SIBLING
    doc = document(
        "default",
        stage="all",
        config=config,
        inputs=[tree_input(), sibling_input(), weights_input(), model_weights_input()],
        outputs=[statistics_output(240)],
        passes=[AGGREGATE_PASS, REDUCE_PASS],
        run=run,
        leaves={"declared": 3, "excluded": 0, "read": 3, "refused": 0},
        target_coverage=coverage(run.numbers["apply_weights"]),
        slurm=True,
    )
    return finish(doc, run)


def _stage_aggregate() -> tuple[dict[str, Any], dict[str, Any]]:
    run = Run()
    checked = read_leaf(run)
    weighted = apply_weights(run, checked)
    write_leaf(run, weighted)
    close_pass_one(run, weighted)
    config = validated()
    config["output"].update({"write_leaves": True, "leaves_stem": "leaves"})
    doc = document(
        "stage_aggregate",
        stage="aggregate",
        config=config,
        inputs=[tree_input(), weights_input()],
        outputs=leaf_outputs(),
        passes=[AGGREGATE_PASS],
        run=run,
        leaves={"declared": 3, "excluded": 0, "read": 3, "refused": 0, "written": 3},
        leaf_format={"written": 3},
    )
    return finish(doc, run)


def _stage_reduce() -> tuple[dict[str, Any], dict[str, Any]]:
    run = Run()
    run.quantile_order({"window_mean": "the window mean", "pool_leaves": "the combine across runs"})
    first = run.add(
        "read_leaves_manifest",
        "read",
        at=RED_RUN,
        dims=([], []),
        cites="mc:2573 mc:2145-2172",
        keys=("output.dir", "output.leaves_stem"),
        inputs=("leaves",),
    )
    identity = run.add(
        "check_leaf_identity",
        "check",
        at=RED_RUN,
        dims=([], []),
        cites="mc:2581 mc:2175-2236",
        keys=("weights.dir", "data.kind", "tree.filename", "tree.levels"),
        reads=(first,),
    )
    short = run.add(
        "refuse_short_window",
        "check",
        at=RED_RUN,
        dims=([], []),
        cites="mc:2310-2321 mc:2395-2408",
        keys=("stats.windows",),
        params={"windows": WINDOWS},
        reads=(identity,),
    )
    planned = plan_blocks(run, short)
    files = run.add(
        "check_leaf_files",
        "check",
        at=RED_RUN,
        dims=([], []),
        cites="mc:2602-2621",
        keys=("output.dir",),
        params={"verify_leaves": False},
        inputs=("leaves",),
        reads=(planned,),
    )
    read = run.add(
        "read_leaves",
        "read",
        at=RED_BLOCK,
        dims=([], [*ORD, "year"]),
        cites="pb:1040-1053 pb:1023-1028 leaves:574-612",
        inputs=("leaves",),
        reads=(files,),
    )
    mean = run.add(
        "window_mean",
        "contract",
        at=RED_BLOCK,
        dims=([*ORD, "year"], [*ORD, "window"]),
        cites="pb:1064 pb:758-788 stats:1243-1384",
        keys=("stats.windows", "stats.summation"),
        params={"windows": WINDOWS, "summation": "exact"},
        reads=(read,),
        linear=True,
    )
    labelled = run.add(
        "label_levels",
        "label",
        at=RED_BLOCK,
        dims=([*ORD, "window"], [*ORD, *LEVELS, "window"]),
        cites="pb:1087-1103",
        keys=("tree.levels",),
        params={"levels": LEVELS},
        reads=(mean,),
    )
    full = [*ORD, *LEVELS, "window"]
    weighted = run.add(
        "attach_model_weight",
        "join",
        at=RED_BLOCK,
        dims=(full, full),
        cites="pb:1114-1115 mc:2329-2333",
        keys=("stats.model_weights", "stats.model_weight_level", "stats.model_weight_names"),
        params={"level": "gcm"},
        inputs=("model_weights",),
        reads=(labelled,),
    )
    pooled = run.add(
        "pool_leaves",
        "stack",
        at=RED_BLOCK,
        dims=(full, full),
        cites="pb:1128",
        reads=(weighted,),
        linear=True,
    )
    last = statistics(
        run,
        pooled,
        full=full,
        drop=("gcm",),
        at=RED_BLOCK,
        cites="pb:1133-1149 " + STATS_CITE,
        weighted=True,
    )
    tail = [*KEPT, "window", "statistic"]
    pool = block_tail(run, last, tail=tail)
    write_out(
        run,
        pool,
        dims=[*A, *tail],
        targets=A,
        cites_cov="mc:2644-2733 mc:1581-1621",
        cites_order="mc:2808-2881 mc:2644-2733",
        cites_write="mc:2669-2733",
        cov_reads=("weight_share",),
    )
    config = model_weight_config(blocks_config())
    leaves_input = {
        "id": "leaves",
        "role": "leaves",
        "path": "pipeline_out/leaves",
        "format": "parquet",
        "produced_by": [
            {
                "title": "Aggregate pass",
                "by": "cilreg pipeline --stage aggregate",
                "note": "An earlier job. Its document is named by hash.",
            }
        ],
        "document_sha256": digest("leaves_manifest"),
    }
    doc = document(
        "stage_reduce",
        stage="reduce",
        config=config,
        inputs=[leaves_input, model_weights_input()],
        outputs=[statistics_output(240)],
        passes=[BLOCKS_PASS],
        run=run,
        leaves={"declared": 3, "excluded": 0, "read": 3, "refused": 0},
        leaf_format={"read": 3},
        target_coverage=coverage(at_input="leaves"),
    )
    return finish(doc, run)


def _blocks_head(run: Run) -> str:
    """Pass 1 of a run by blocks: leaves and their document (A.2)."""
    checked = read_leaf(run)
    weighted = apply_weights(run, checked)
    write_leaf(run, weighted)
    return close_pass_one(run, weighted)


def _blocks_document(
    case: str,
    run: Run,
    config: dict[str, Any],
    *,
    output: dict[str, Any],
    inputs: list[dict[str, Any]] | None = None,
    refusals: list[dict[str, Any]] | None = None,
    leaves: dict[str, int] | None = None,
) -> dict[str, Any]:
    return document(
        case,
        stage="all",
        config=config,
        inputs=inputs or [tree_input(), weights_input()],
        outputs=[*leaf_outputs(), output],
        passes=[AGGREGATE_PASS, BLOCKS_PASS],
        run=run,
        leaves=leaves or {"declared": 3, "excluded": 0, "read": 3, "refused": 0, "written": 3},
        leaf_format={"written": 3, "read": 3},
        target_coverage=coverage(run.numbers["apply_weights"]),
        refusals=refusals,
    )


def _warming() -> tuple[dict[str, Any], dict[str, Any]]:
    run = Run()
    levels = run.add(
        "assign_warming_levels",
        "select",
        at=AGG_RUN,
        dims=(["gcm", "year"], ["gcm", "window"]),
        cites="mc:1151 mc:2459-2477 mc:381-410 wl:405-545",
        keys=(
            "stats.warming_levels.levels",
            "stats.warming_levels.half_width",
            "stats.warming_levels.reference_period",
            "stats.warming_levels.offset",
            "stats.warming_levels.periods",
            "stats.warming_levels.join",
        ),
        params={
            "levels": [1.5, 2.0],
            "half_width": 0.25,
            "reference_period": [1986, 2005],
            "offset": 0.61,
            "join": "declared",
        },
        inputs=("gmst",),
        linear=False,
    )
    manifest = _blocks_head(run)
    short = run.add(
        "refuse_short_window",
        "check",
        at=RED_RUN,
        dims=([], []),
        cites="mc:2318-2321 mc:2278-2282 mc:2395-2408",
        keys=("stats.warming_levels.periods",),
        reads=(manifest,),
    )
    planned = plan_blocks(run, short)
    read = run.add(
        "read_leaves",
        "read",
        at=RED_BLOCK,
        dims=([], [*ORD, "year"]),
        cites="pb:1040-1053 pb:1023-1028 mc:2427-2428",
        reads=("write_leaf", planned),
    )
    spans = run.add(
        "check_whole_spans",
        "check",
        at=RED_BLOCK,
        dims=([*ORD, "year"], [*ORD, "year"]),
        cites="pb:1059-1060 pb:899-926",
        keys=("stats.warming_levels.periods",),
        reads=(levels, read),
    )
    mean = run.add(
        "warming_span_mean",
        "contract",
        at=RED_BLOCK,
        dims=([*ORD, "year"], [*ORD, "window"]),
        cites="mc:2440-2441 pb:779-787 mc:2278-2282",
        keys=("stats.warming_levels.periods", "stats.summation"),
        params={"summation": "exact"},
        reads=(spans,),
        linear=True,
    )
    full = [*ORD, *LEVELS, "window"]
    labelled = run.add(
        "label_levels",
        "label",
        at=RED_BLOCK,
        dims=([*ORD, "window"], full),
        cites="pb:1087-1103",
        keys=("tree.levels",),
        params={"levels": LEVELS},
        reads=(mean,),
    )
    # Each member row carries its bin member (pb:1104-1109). The count is taken after the
    # checks, with the other counts (pb:1148-1149, pb:885-886), so it is one step there.
    pooled = run.add(
        "pool_leaves",
        "stack",
        at=RED_BLOCK,
        dims=(full, full),
        cites="pb:1128",
        reads=(labelled,),
        linear=True,
    )
    last = statistics(
        run,
        pooled,
        full=full,
        drop=("gcm",),
        at=RED_BLOCK,
        cites="pb:1133-1149 " + STATS_CITE,
        weighted=False,
        counts=("n_members", "n_models"),
        forced=True,
        after=(("n_bin_members",), "pb:1104-1109 pb:1148-1149 pb:885-886"),
    )
    tail = [*KEPT, "window", "statistic"]
    pool = block_tail(run, last, tail=tail)
    labels = [*A, *KEPT, "warming_level", "window", "statistic"]
    split = run.add(
        "split_warming_label",
        "label",
        at=RED_RUN,
        dims=([*A, *tail], labels),
        cites="mc:2630-2643 mc:2634-2640",
        reads=(pool,),
    )
    write_out(
        run,
        split,
        dims=labels,
        targets=A,
        cites_cov="mc:2644-2733 mc:1581-1621",
        cites_order="mc:2808-2881 mc:2644-2733",
        cites_write="mc:2669-2733",
    )
    config = blocks_config(windows=[], model_dims=["gcm"])
    config["stats"]["warming_levels"] = {
        "gmst": "gmst/gmst.csv",
        "member": ["gcm"],
        "reference_period": [1986, 2005],
        "offset": 0.61,
        "levels": [1.5, 2.0],
        "half_width": 0.25,
        "smoothing": "unknown",
        "join": "declared",
        "periods": [{"gmst_span": [2000, 2100], "impact_span": [2040, 2059]}],
    }
    gmst = {
        "id": "gmst",
        "role": "gmst",
        "path": "gmst/gmst.csv",
        "format": "csv",
        "sha256": digest("gmst"),
    }
    out = statistics_output(
        240,
        time=("warming_level", "window"),
        counts=("n_members", "n_models", "n_bin_members"),
    )
    doc = _blocks_document(
        "warming", run, config, output=out, inputs=[tree_input(), weights_input(), gmst]
    )
    for statistic in ("sample_mean", "sample_quantiles"):
        run.order(
            "assign_warming_levels",
            statistic,
            LEVELS_FIRST,
            "mc:2459-2477 wl:405-545 pb:1133-1149",
        )
    run.quantile_order(
        {
            "apply_weights": "the spatial sum",
            "warming_span_mean": "the mean over the warming span",
            "pool_leaves": "the combine across runs",
        }
    )
    doc, cites = finish(doc, run)
    return doc, cites


def _pooled_or_per_year(case: str) -> tuple[dict[str, Any], dict[str, Any]]:
    pooled = case == "pooled"
    run = Run()
    last = _blocks_head(run)
    if pooled:
        last = run.add(
            "refuse_short_window",
            "check",
            at=RED_RUN,
            dims=([], []),
            cites="mc:2318 mc:2395-2408 mc:2310-2321",
            keys=("stats.windows",),
            params={"windows": WINDOWS},
            reads=(last,),
        )
    planned = plan_blocks(run, last)
    read = run.add(
        "read_leaves",
        "read",
        at=RED_BLOCK,
        dims=([], [*ORD, "year"]),
        cites="pb:1040-1053 pb:1023-1028 mc:2427-2428",
        reads=("write_leaf", planned),
    )
    if pooled:
        after = ["window", "year"]
        timed = run.add(
            "label_years",
            "label",
            at=RED_BLOCK,
            dims=([*ORD, "year"], [*ORD, *after]),
            cites="pb:791-821",
            keys=("stats.windows", "stats.time_col"),
            params={"windows": WINDOWS},
            reads=(read,),
            linear=True,
        )
        drop: tuple[str, ...] = ("gcm", "year")
        tail = [*KEPT, "window", "statistic"]
        rows = 240
        counts: tuple[str, ...] = ("n_members", "n_sample", "n_models")
    else:
        after = ["year"]
        timed = run.add(
            "keep_years",
            "select",
            at=RED_BLOCK,
            dims=([*ORD, "year"], [*ORD, "year"]),
            cites="pb:838-851 mc:590-613 mc:2696-2706",
            keys=("stats.years", "stats.time_col"),
            params={"years": [2040, 2099]},
            reads=(read,),
            linear=True,
        )
        drop = ("gcm",)
        tail = [*KEPT, "year", "statistic"]
        rows = 7200
        counts = ()
    full = [*ORD, *LEVELS, *after]
    labelled = run.add(
        "label_levels",
        "label",
        at=RED_BLOCK,
        dims=([*ORD, *after], full),
        cites="pb:1087-1103",
        keys=("tree.levels",),
        params={"levels": LEVELS},
        reads=(timed,),
    )
    pool = run.add(
        "pool_leaves",
        "stack",
        at=RED_BLOCK,
        dims=(full, full),
        cites="pb:1128",
        reads=(labelled,),
        linear=True,
    )
    checked = statistics(
        run,
        pool,
        full=full,
        drop=drop,
        at=RED_BLOCK,
        cites="pb:1133-1149 pb:1135-1136 " + STATS_CITE,
        weighted=False,
        counts=("n_models",) if pooled else None,
        after=((("n_sample", "n_members"), "pb:1148-1149 pb:863-884") if pooled else None),
    )
    pooled_blocks = block_tail(run, checked, tail=tail)
    write_out(
        run,
        pooled_blocks,
        dims=[*A, *tail],
        targets=A,
        cites_cov="mc:2644-2733 mc:1581-1621",
        cites_order="mc:2808-2881 mc:2818-2820 mc:2644-2733",
        cites_write="mc:2669-2733",
    )
    if pooled:
        config = blocks_config(time_reduction="pooled", include_n_members=True, model_dims=["gcm"])
    else:
        config = blocks_config(time_reduction="per_year", windows=[], years=[2040, 2099])
    out = statistics_output(rows, time=tuple(["window"] if pooled else ["year"]), counts=counts)
    doc = _blocks_document(case, run, config, output=out)
    run.quantile_order(
        {"apply_weights": "the spatial sum", "pool_leaves": "the combine across runs"}
    )
    return finish(doc, run)


def _join_multiply() -> tuple[dict[str, Any], dict[str, Any]]:
    run = Run()
    run.quantile_order(
        {
            "apply_weights": "the spatial sum",
            "window_mean": "the window mean",
            "pool_leaves": "the combine across runs",
        }
    )
    checked = read_leaf(run)
    joined = run.add(
        "join",
        "join",
        at=AGG,
        dims=([*S, "year"], [*S, "year"]),
        cites="mc:3149-3154 joins:60-68 mc:1183-1185 mc:1858-1873",
        keys=("join[0]", "join[0].at", "join[0].on_missing"),
        params={
            "name": "price",
            "keys": {"hierid": "hierid"},
            "at": "source",
            "on_missing": "error",
        },
        inputs=("price",),
        reads=(checked,),
    )
    scaled = run.add(
        "multiply",
        "map",
        at=AGG,
        dims=([*S, "year"], [*S, "year"]),
        cites="mc:3155-3164 steps:28-35 steps:55-59 steps:101-149 mc:275-285",
        keys=("step[0]", "step[0].at", "step[0].by"),
        params={"op": "multiply", "at": "source", "by": "price"},
        reads=(joined,),
        linear=True,
    )
    weighted = apply_weights(run, scaled)
    pooled = window_flow(run, weighted, key=A, model_weights=False, rows=(8100, 180))
    last = statistics(
        run,
        pooled,
        full=[*A, *LEVELS, "window"],
        drop=("gcm",),
        at=RED_RUN,
        cites="mc:1379-1390 " + STATS_CITE,
        weighted=False,
    )
    write_out(
        run,
        last,
        dims=[*A, *KEPT, "window", "statistic"],
        targets=A,
        cites_cov="mc:1398-1405 mc:1581-1621",
        cites_order="mc:1406 mc:2808-2881",
        cites_write="mc:1409-1468",
    )
    config = validated()
    config["join"] = [
        {
            "name": "price",
            "path": "tables/price.csv",
            "format": "csv",
            "value": "price",
            "keys": {"hierid": "hierid"},
            "at": "source",
            "on_missing": "error",
        }
    ]
    config["step"] = [{"op": "multiply", "at": "source", "by": "price"}]
    table = {
        "id": "price",
        "role": "join_table",
        "path": "tables/price.csv",
        "format": "csv",
        "sha256": digest("price"),
    }
    doc = document(
        "join_multiply",
        stage="all",
        config=config,
        inputs=[tree_input(), weights_input(), table],
        outputs=[statistics_output(240)],
        passes=[AGGREGATE_PASS, REDUCE_PASS],
        run=run,
        leaves={"declared": 3, "excluded": 0, "read": 3, "refused": 0},
        target_coverage=coverage(run.numbers["apply_weights"]),
    )
    return finish(doc, run)


def _passthrough() -> tuple[dict[str, Any], dict[str, Any]]:
    run = Run()
    run.quantile_order({"window_mean": "the window mean", "pool_leaves": "the combine across runs"})
    checked = read_leaf(run, region="data.region_col")
    pooled = window_flow(run, checked, key=S, model_weights=False, rows=(135000, 3000))
    last = statistics(
        run,
        pooled,
        full=[*S, *LEVELS, "window"],
        drop=("gcm",),
        at=RED_RUN,
        cites="mc:1379-1390 " + STATS_CITE,
        weighted=False,
        shares=False,
    )
    write_out(
        run,
        last,
        dims=[*S, *KEPT, "window", "statistic"],
        targets=None,
        cites_cov="",
        cites_order="mc:1406 mc:2808-2881",
        cites_write="mc:1409-1468",
    )
    config = validated()
    del config["weights"]
    config["data"]["region_col"] = "hierid"
    doc = document(
        "passthrough",
        stage="all",
        config=config,
        inputs=[tree_input(produced=False)],
        outputs=[statistics_output(4000, key=S, share=False)],
        passes=[AGGREGATE_PASS, REDUCE_PASS],
        run=run,
        leaves={"declared": 3, "excluded": 0, "read": 3, "refused": 0},
        target_coverage=None,
    )
    case, cites = finish(doc, run)
    cites["fields"]["target_coverage"] = cite("mc:3179-3187 mc:1398-1405")
    return case, cites


def _no_version() -> tuple[dict[str, Any], dict[str, Any]]:
    """The key set of a manifest the library writes today (pipelines/montecarlo.py:1419-1467).

    The values are synthetic. The paths are absolute, as the library writes them. There is no
    schema_version.
    """
    models = ("CCSM4", "MIROC5", "NorESM1-M")
    leaves = [
        {
            "leaf": ["batch0", "rcp85", model, "low", "SSP3"],
            "path": f"{ROOT}/montecarlo/batch0/rcp85/{model}/low/SSP3/{FILENAME}",
            "rows_in": 45000,
            "rows_out": 2700,
            "rows_reduced": 60,
            "coverage": {},
            "target_coverage": {"basis": "pop_raw", "left_out": {}, "partial": {"count": 0}},
            "output": None,
            "worker_peak_gb": 0.15,
            "error": None,
        }
        for model in models
    ]
    doc: dict[str, Any] = {
        "$comment": "",
        "leaves": leaves,
        "n_leaves": 3,
        "stage": "all",
        "leaves_manifest": None,
        "artifact_sha256": {"table": digest("table"), "manifest": digest("artifact_manifest")},
        "weight": "pop",
        "spatial_aggregation": "weighted",
        "kind": "extensive",
        "data_version": "world-combo-201710",
        "artifact_source_version": "synthetic-source-1",
        "artifact_regions_version": "synthetic-regions-1",
        "sample_dims": ["gcm"],
        "windows": ["2040-2059", "2080-2099"],
        "quantiles": QUANTILES,
        "quantile_method": "inverted_cdf",
        "plain_median": "synthetic sentence: plain_median is True on the q50 of lower_step",
        "summation": "exact",
        "time_reduction": "window_mean",
        "years": None,
        "warming_levels": None,
        "target_coverage": {
            "basis": "pop_raw",
            "left_out": {},
            "partial": {"count": 0, "smallest": None, "targets": []},
        },
        "reduced": None,
        "model_weights": f"{ROOT}/model_weights/smme.csv",
        "model_weight_level": "gcm",
        "model_weight_names": None,
        "model_dims": ["gcm"],
        "model_weights_record": {
            "path": f"{ROOT}/model_weights/smme.csv",
            "sha256": digest("model_weights"),
            "table_names": list(models),
            "table_names_unused": [],
            "members": [{"row": 0, "weight": 0.4, "n_leaves": 1}],
            "unmatched_rows": [],
        },
        "subtract_filename": None,
        "excluded_leaves": [],
        "aggregate_threads": 1,
        "package_versions": {"cil_regionalization": "0.5.0", "pandas": "0.0.0-synthetic"},
    }
    fields: dict[str, Any] = {key: cite("mc:1419-1467") for key in doc}
    fields["$comment"] = CONTRACT_ONLY
    fields["leaves"] = cite("mc:1419-1467 mc:3295-3312 mc:3237 mc:3247")
    fields["model_weights_record"] = cite("mc:1419-1467 mw:163")
    return doc, {"ops": {}, "fields": fields}


def _build() -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    cases: dict[str, dict[str, Any]] = {}
    cites: dict[str, dict[str, Any]] = {}
    for name, make in (
        ("default", _default),
        ("stage_aggregate", _stage_aggregate),
        ("stage_reduce", _stage_reduce),
        ("warming", _warming),
        ("pooled", lambda: _pooled_or_per_year("pooled")),
        ("per_year", lambda: _pooled_or_per_year("per_year")),
        ("join_multiply", _join_multiply),
        ("passthrough", _passthrough),
        ("no_version", _no_version),
    ):
        cases[name], cites[name] = make()
    cases["newer_version"] = copy.deepcopy(cases["default"])
    cases["newer_version"]["schema_version"] = 1
    cites["newer_version"] = copy.deepcopy(cites["default"])
    for name, doc in cases.items():
        doc["$comment"] = (
            f"contract draft fixture · {name} · cil_regionalization {COMMIT} · synthetic"
        )
    return cases, cites


CASES, CITES = _build()
#: Cases whose version the reader does not read. They have a manifest only.
MANIFEST_ONLY = ("no_version", "newer_version")
