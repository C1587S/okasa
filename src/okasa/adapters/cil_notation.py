"""okasa's notation for the ops of cil_regionalization documents.
This module is internal.

The table is okasa's presentation, keyed by op name: a title, a verb, a symbol and a formula
for each op. It states nothing about order, linearity or commutation. Those come from the
document alone. Every key is a name of the vendored op registry. An op of the
registry with no entry is drawn from the document with its sentence.

The letters and meanings of the dimensions are copies of the ones in the config adapter, so
that a figure reads the same whichever path made it. The reader does not import that adapter.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

__all__ = ["DIM_NOTATION", "INPUT_NOTATION", "NOTATION", "Notation", "indexed"]


@dataclass(frozen=True)
class Notation:
    """How okasa draws one op of the registry.

    Attributes
    ----------
    title, verb
        The label of the step, and the plan verb: ``read``, ``subtract``, ``contract`` and so on.
    concept
        A concept of okasa's vocabulary, or None. Only the conflict check reads its ``linear``.
    kinds
        The document kinds this notation can draw. Another kind is drawn from the document.
    symbol
        TeX of the operator, for the spec node.
    formula, formula_tex
        The formula as plain text and as TeX lines.
    level
        The processing level of what the step makes.
    """

    title: str
    concept: str | None
    verb: str
    kinds: tuple[str, ...]
    symbol: str | None
    formula: str
    formula_tex: tuple[str, ...]
    level: Literal["D1", "D2", "D3"] | None


def _n(
    title: str,
    concept: str | None,
    verb: str,
    kind: str,
    symbol: str | None,
    formula: str,
    tex: str,
    level: Literal["D1", "D2", "D3"],
) -> Notation:
    return Notation(title, concept, verb, (kind,), symbol, formula, (tex,), level)


#: Notation by op name. Every key is a name of the vendored registry.
NOTATION: dict[str, Notation] = {
    "read_leaf": _n(
        "read a leaf",
        "table",
        "read",
        "read",
        None,
        "V ← leaf",
        r"V \leftarrow \mathrm{leaf}",
        "D1",
    ),
    "read_sibling": _n(
        "read the sibling",
        "table",
        "read",
        "read",
        None,
        "V^hist ← sibling",
        r"V^{\mathrm{hist}} \leftarrow \mathrm{sibling}",
        "D1",
    ),
    "subtract": _n(
        "subtract the sibling",
        "difference",
        "subtract",
        "map",
        r"V - V^{\mathrm{hist}}",
        "X = V − V^hist",
        r"X = V - V^{\mathrm{hist}}",
        "D1",
    ),
    "multiply": _n(
        "multiply each value", None, "map", "map", r"\times", "X = X × F", r"X = X \times F", "D1"
    ),
    "join": _n(
        "join a column",
        "join",
        "join",
        "join",
        r"\operatorname{attach}",
        "X = attach(X, F)",
        r"X = \operatorname{attach}(X, F)",
        "D1",
    ),
    "apply_weights": _n(
        "apply weights",
        "contract",
        "contract",
        "contract",
        r"\sum_r",
        "Y = Σr X W",
        r"Y = \sum_r X W",
        "D2",
    ),
    "window_mean": _n(
        "window means",
        "resample",
        "resample",
        "contract",
        r"\operatorname{mean}_{t \in w}",
        "M = mean[t ∈ w](Y)",
        r"M = \operatorname{mean}_{t \in w}(Y)",
        "D2",
    ),
    "label_years": _n(
        "label the years of each window",
        None,
        "label",
        "label",
        r"t \in w",
        "M = label[t ∈ w](Y)",
        r"M = \operatorname{label}_{t \in w}(Y)",
        "D2",
    ),
    "keep_years": _n(
        "keep the years",
        "select",
        "select",
        "select",
        r"t \in \mathrm{years}",
        "M = Y[t ∈ years]",
        r"M = Y_{t \in \mathrm{years}}",
        "D2",
    ),
    "warming_span_mean": _n(
        "span means at a warming level",
        "resample",
        "resample",
        "contract",
        r"\operatorname{mean}_{t \in \mathrm{span}}",
        "M = mean[t ∈ span](Y)",
        r"M = \operatorname{mean}_{t \in \mathrm{span}}(Y)",
        "D2",
    ),
    "sample_mean": _n(
        "mean over the sample",
        "mean",
        "reduce",
        "reduce",
        r"\bar{M}^{\omega}",
        "z[mean] = M̄^ω[b,g]",
        r"z_{\mathrm{mean}} = \bar{M}^{\omega}_{b,g}",
        "D3",
    ),
    "sample_quantiles": _n(
        "quantiles over the sample",
        "quantiles",
        "statistic",
        "reduce",
        r"Q^{\omega}_{q}",
        "zq = Q^ω[q;b,g](M, ω)",
        r"z_q = Q^{\omega}_{q;\,b,g}(M, \omega)",
        "D3",
    ),
    "stack_statistics": _n(
        "stack the statistic rows",
        "join",
        "join",
        "stack",
        r"\operatorname{stack}",
        "z = stack(z[mean], zq)",
        r"z = \operatorname{stack}(z_{\mathrm{mean}}, z_q)",
        "D3",
    ),
    "weight_share": _n(
        "share of the weight basis",
        "statistic",
        "statistic",
        "reduce",
        r"\min",
        "φ = min_g σ",
        r"\phi = \min_{g} \sigma",
        "D3",
    ),
    "write_statistics": _n(
        "write the statistics",
        None,
        "write",
        "write",
        None,
        "z → statistics",
        r"z \to \mathrm{statistics}",
        "D3",
    ),
}


def _t(title: str, *kinds: str) -> Notation:
    """An op with a title and no symbol or formula: the registry sentence says what it does."""
    return Notation(title, None, kinds[0], kinds, None, "", (), None)


#: Ops of the registry that okasa gives a title and nothing else.
_TITLED: dict[str, Notation] = {
    "assign_warming_levels": _t("assign warming levels", "select"),
    "refuse_statistics": _t("refuse statistics", "check"),
    "check_level_names": _t("check the level names", "check"),
    "exp": _t("take the exponential", "map"),
    "add": _t("add to each value", "map"),
    "min": _t("take the smaller value", "map"),
    "divide": _t("divide each value", "map"),
    "recentre": _t("recentre the values", "map"),
    "drop_zero_denominator": _t("drop zero denominators", "select"),
    "write_leaf": _t("write a leaf", "write"),
    "split_targets": _t("summarise the left-out targets", "reduce"),
    "write_leaves_manifest": _t("write the leaves document", "write"),
    "read_leaves_manifest": _t("read the leaves document", "read"),
    "check_leaf_identity": _t("check the leaf identity", "check"),
    "refuse_short_window": _t("refuse a short window", "check"),
    "plan_blocks": _t("plan the blocks", "order"),
    "check_leaf_files": _t("check the leaf files", "check"),
    "read_leaves": _t("read the leaves back", "read"),
    "check_whole_spans": _t("check the whole spans", "check"),
    "label_levels": _t("label the tree levels", "label"),
    "attach_model_weight": _t("attach the model weight", "join"),
    "pool_leaves": _t("pool the leaves", "stack"),
    "count_members": _t("count the members", "reduce", "join"),
    "refuse_infinite": _t("refuse infinite values", "check"),
    "check_quantile_order": _t("check the quantile order", "check"),
    "attach_target_ids": _t("attach the target ids", "relabel"),
    "pool_blocks": _t("pool the blocks", "stack"),
    "split_warming_label": _t("split the warming label", "label"),
    "target_coverage": _t("summarise target coverage", "reduce"),
    "order_rows": _t("order the rows", "order"),
    "write_reduced": _t("write the reduced file", "write"),
    "fill_zero_targets": _t("fill empty targets with zero", "map"),
    "combine_runs": _t("combine runs", "contract"),
}
NOTATION.update({k: v for k, v in _TITLED.items() if k not in NOTATION})


def _letters(removed: Sequence[str]) -> str:
    return ",".join(DIM_NOTATION.get(d, (d,))[0] for d in removed)


def _sub(letters: str) -> str:
    return f"{{{letters}}}" if "," in letters else letters


def indexed(
    op: str,
    removed: Sequence[str],
    weighted: bool,
    params: Mapping[str, Any] | None = None,
    operand: tuple[str, str] | None = None,
) -> tuple[str | None, str, tuple[str, ...]] | None:
    """Symbol, formula and TeX of an op whose indices are the document's removed columns.

    The notation gives the operator and the symbols. The subscripts are the columns the step
    removes, as the document states them. The weight ω shows on a statistic only when the step
    states ``params.weighted``. ``operand`` is the text and TeX symbol of the array the step
    reads, as the step before draws it. ``None`` for an op with no index or operand.
    """
    letters = _letters(removed)
    sub = _sub(letters)
    params = params or {}
    x, xt = operand or ("", "")
    w_text, w_tex = ("^ω", r"^{\omega}") if weighted else ("", "")
    if op == "apply_weights":
        return _apply_weights(letters, sub, str(params.get("kind")), x or "X", xt or "X")
    if op == "sample_mean":
        return (
            rf"\bar{{M}}{w_tex}",
            f"z[mean] = M̄{w_text}[{letters}]",
            (rf"z_{{\mathrm{{mean}}}} = \bar{{M}}{w_tex}_{sub}",),
        )
    if op == "sample_quantiles":
        operand_text = "M, ω" if weighted else "M"
        tex_operand = "M, \\omega" if weighted else "M"
        return (
            rf"Q{w_tex}_{{q}}",
            f"zq = Q{w_text}[q;{letters}]({operand_text})",
            (rf"z_q = Q{w_tex}_{{q;\,{letters}}}({tex_operand})",),
        )
    if op == "weight_share":
        low = f"_{sub}" if letters else ""
        return (r"\min", f"φ = min{low} σ", (rf"\phi = \min{low} \sigma",))
    if operand is None:
        return None
    if op in ("window_mean", "label_years", "warming_span_mean"):
        return _over_operand(op, x, xt)
    if op == "keep_years":
        return (
            r"t \in \mathrm{years}",
            f"M = {x}[t ∈ years]",
            (rf"M = {xt}_{{t \in \mathrm{{years}}}}",),
        )
    if op == "multiply":
        dot = "·" if "constant" in params else "×"
        right, right_tex = ("c", "c") if "constant" in params else ("F", "F")
        tex_dot = r"\cdot" if "constant" in params else r"\times"
        return (
            tex_dot,
            f"X = {x} {dot} {right}",
            (rf"X = {xt} {tex_dot} {right_tex}",),
        )
    return None


def _apply_weights(
    letters: str, sub: str, kind: str, x: str, xt: str
) -> tuple[str | None, str, tuple[str, ...]]:
    """One formula for each kind of ``apply_weights``, else none (the library's apply.py)."""
    if kind == "extensive":
        return (rf"\sum_{sub}", f"Y = Σ{letters} {x} W", (rf"Y = \sum_{sub} {xt} W",))
    if kind == "intensive":
        return (
            rf"\sum_{sub}",
            f"Y = Σ{letters} {x} W / Σ[{letters}: {x}≠NaN] W",
            (rf"Y = \sum_{sub} {xt} W / \sum_{{{letters}:\, {xt} \neq \mathrm{{NaN}}}} W",),
        )
    if kind == "ratio":
        return (
            rf"\sum_{sub}",
            f"Y = Σ[{letters}∈C] N W / Σ[{letters}∈C] D W",
            (rf"Y = \sum_{{{letters} \in C}} N W / \sum_{{{letters} \in C}} D W",),
        )
    return (None, "", ())


def _over_operand(op: str, x: str, xt: str) -> tuple[str | None, str, tuple[str, ...]]:
    if op == "window_mean":
        return (
            r"\operatorname{mean}_{t \in w}",
            f"M = mean[t ∈ w]({x})",
            (rf"M = \operatorname{{mean}}_{{t \in w}}({xt})",),
        )
    if op == "label_years":
        return (
            r"t \in w",
            f"M = label[t ∈ w]({x})",
            (rf"M = \operatorname{{label}}_{{t \in w}}({xt})",),
        )
    return (
        r"\operatorname{mean}_{t \in \mathrm{span}}",
        f"M = mean[t ∈ span]({x})",
        (rf"M = \operatorname{{mean}}_{{t \in \mathrm{{span}}}}({xt})",),
    )


#: Title and plain symbol of an input by its role. Another role reads as its own words.
INPUT_NOTATION: dict[str, tuple[str, str]] = {
    "tree": ("Tree of leaf files", "V"),
    "sibling": ("Sibling files", "V^hist"),
    "weights": ("Weights artifact", "W"),
    "model_weights": ("Model weights", "ω"),
    "gmst": ("GMST table", "T"),
    "join_table": ("Join table", "F"),
    "leaves": ("Leaves of an earlier job", "L"),
}

_LEVEL_LETTERS = {"batch": "b", "gcm": "g", "rcp": "p", "iam": "i", "ssp": "s"}
_LEVEL_MEANINGS = {
    "batch": "batch of Monte Carlo draws",
    "gcm": "climate model",
    "rcp": "emissions scenario (RCP)",
    "iam": "economic model",
    "ssp": "socioeconomic scenario (SSP)",
}
_LEVEL_ROLES = {
    "batch": "ensemble",
    "gcm": "ensemble",
    "rcp": "scenario",
    "ssp": "scenario",
    "iam": "scenario",
}

#: Symbol, role and meaning of a key column by name. Another name is its own symbol, role other.
DIM_NOTATION: dict[str, tuple[str, str, str]] = {
    "hierid": ("r", "spatial", "source region"),
    "ISO": ("c", "target", "country code of a target region"),
    "ID_1": ("a", "target", "first-level id of a target region"),
    "target_ordinal": ("k", "target", "ordinal of a target region in the weights artifact"),
    "year": ("t", "time", "year"),
    "window": ("w", "time", "time window"),
    "statistic": ("q", "statistic", "statistic row: the mean and the quantiles"),
    "warming_level": ("l", "physical", "warming level"),
    **{
        name: (_LEVEL_LETTERS[name], _LEVEL_ROLES[name], _LEVEL_MEANINGS[name])
        for name in _LEVEL_LETTERS
    },
}
