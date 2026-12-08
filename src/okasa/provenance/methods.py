"""A paragraph for the methods section of a paper, built from a plan and nothing else.

Every clause comes from a field of the plan: the tool and its version, the loads, the
operations with their dimension changes, the weights, the statistics, what the plan says of
the order of the steps and the hash of the config file. A clause the plan cannot support is
not written. A plan without sizes says so and prints no number. A plan describes a run, so
the text is in the present tense. Only a document that holds measurements (coverage,
refusals) gets the past tense, and only for what it measured.

The text is prose. A verb comes from the kind of the step and from its declared properties:
the transform, the weights, the statistic labels. Never from the name of a tool. A step the
plan gives no verb for is named by its title. Steps that change no value and no dimension
are folded into one closing sentence. Formulas are copied from the plan as they are. Config
keys and the full hash appear only with ``verbose``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from okasa.provenance.coverage import stated_methods
from okasa.provenance.model import Output, PlanDocument, Step

__all__ = ["methods_paragraph"]

#: Characters of the config hash in the plain text.
SHORT_HASH = 12

#: Kinds of step that change no value and no dimension of the data: they fold into one sentence.
QUIET_KINDS = frozenset({"read", "label", "join", "stack", "order", "write", "relabel"})

#: Kinds whose formula only names a file: it is not repeated in the text.
FILE_KINDS = frozenset({"read", "write", "load"})

#: First words of a title that read as a verb. The title of a step says what it does.
IMPERATIVES = frozenset(
    [
        "apply",
        "assign",
        "attach",
        "check",
        "clamp",
        "compute",
        "count",
        "expand",
        "extrapolate",
        "fit",
        "fold",
        "keep",
        "label",
        "map",
        "multiply",
        "order",
        "plan",
        "pool",
        "read",
        "rebase",
        "refuse",
        "relabel",
        "select",
        "sort",
        "split",
        "stack",
        "subtract",
        "sum",
        "summarise",
        "summarize",
        "take",
        "write",
    ]
)


def _join(items: list[str]) -> str:
    """``a``, ``a and b``, ``a, b and c``."""
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _count(n: int) -> str:
    return f"{n:,}"


def _values(n: int) -> str:
    return f"{_count(n)} value{'' if n == 1 else 's'}"


def _label(step: Step) -> str:
    """An operation title in words, as in ``apply weights (extensive)``."""
    head, _, tail = step.title.partition(" · ")
    first, sep, rest = head.strip().partition(" ")
    text = first.replace("_", " ") + sep + rest  # a name later in the title stays as written
    return f"{text} ({tail.strip()})" if tail.strip() else text


def _source_label(step: Step) -> str:
    """The title of a load without the file names that follow ``·``."""
    return step.title.split(" · ")[0].strip()


def _s(word: str) -> str:
    """The plural, or the third person of a verb, of one word."""
    if re.search(r"(s|x|z|ch|sh)$", word):
        return word + "es"
    if re.search(r"[^aeiou]y$", word):
        return word[:-1] + "ies"
    return word + "s"


def _plural(text: str) -> str:
    """``climate model`` to ``climate models``, ``batch of draws`` to ``batches of draws``."""
    head, sep, rest = text.partition(" of ")
    words = head.split(" ")
    words[-1] = _s(words[-1])
    return " ".join(words) + sep + rest


def _the(label: str) -> str:
    """``the`` and a label, with the first word in lower case unless it is a name."""
    first, _, rest = label.partition(" ")
    second = rest.split(" ")[0]
    name = (
        first[1:] != first[1:].lower()  # FaIR, GMST
        or first.isupper()
        or (len(second) > 1 and second[:1].isupper())  # Monte Carlo
    )
    return f"the {label if name else first[:1].lower() + first[1:] + (' ' + rest if rest else '')}"


def _lower(text: str) -> str:
    """The first letter in lower case, unless the first word is a name or a symbol."""
    return text[:1].lower() + text[1:] if text[1:2].islower() else text


def _imperative(step: Step) -> str | None:
    """The title as a verb phrase in the third person, when the title starts with a verb."""
    title = _label(step)
    first = title.split(" ")[0]
    if first.lower() in IMPERATIVES and not re.search(r"[,:]", title):
        return _s(first.lower()) + title[len(first) :]
    return None


class _Words:
    """Dimension names in words, from the meaning the plan gives each dimension."""

    def __init__(self, plan: PlanDocument) -> None:
        self.words = {d.name: self._clean(d.meaning, d.name) for d in plan.dims}
        self.values = {d.name: d.values for d in plan.dims}
        self.sizes = {d.name: d.size for d in plan.dims}

    @staticmethod
    def _clean(meaning: str | None, name: str) -> str:
        text = (meaning or "").split(". ")[0]
        text = re.sub(r"\s*\([^)]*\)", "", text)  # a note in brackets
        text = re.split(r"[:,]", text)[0].strip().rstrip(".")
        return text or name.replace("_", " ")

    def __call__(self, name: str) -> str:
        return self.words.get(name, name.replace("_", " "))

    def many(self, names: list[str]) -> str:
        return _join([self(n) for n in names])

    def plural(self, name: str) -> str:
        return _plural(self(name))

    def counted(self, name: str, size: int | None = None) -> str:
        """``3 climate models``, or ``climate models`` when no size is known."""
        size = size if size is not None else self.sizes.get(name)
        if size is None:
            return self.plural(name)
        return f"{_count(size)} {self.plural(name) if size != 1 else self(name)}"


def _config_values(plan: PlanDocument) -> dict[str, dict[str, str]]:
    """Config value of each key, per spec node, as the spec states it."""
    found: dict[str, dict[str, str]] = {}
    for node in (plan.spec or {}).get("nodes") or []:
        values = {
            c["key"]: str(c["value"])
            for c in node.get("config") or []
            if isinstance(c, dict) and c.get("key") and c.get("value") is not None
        }
        if values:
            found[str(node.get("id"))] = values
    return found


def _is_before(step: Step) -> bool:
    """True for a step in the group that the plan names ``Before the tool``."""
    return step.op != "load" and (step.group_title or "").strip().lower() == "before the tool"


def _node_label(plan: PlanDocument, name: str) -> str:
    """The label of a node of the spec without the file names after ``·``, else its id."""
    for node in (plan.spec or {}).get("nodes") or []:
        if isinstance(node, dict) and node.get("id") == name and node.get("label"):
            return str(node["label"]).split(" · ")[0].strip()
    return name.replace("_", " ")


def _before_inputs(plan: PlanDocument) -> list[tuple[Step, Output]]:
    """What steps before the tool hand to the tool: the outputs that no such step reads.

    These are inputs of the tool. The plan draws their producers as steps, and the tool
    does not run them.
    """
    before = [s for s in plan.steps if _is_before(s)]
    read = {i for s in before for i in s.inputs}
    return [(s, o) for s in before for o in s.outputs if o.name not in read]


def _chain(plan: PlanDocument, last: Step) -> list[Step]:
    """The steps before the tool that lead to ``last``, in the order they ran."""
    made = {o.name: s for s in plan.steps if _is_before(s) for o in s.outputs}
    chain = [last]
    while True:
        feeders = [made[i] for i in chain[0].inputs if i in made]
        if not feeders:
            return chain
        chain.insert(0, feeders[0])


def _before_loads(plan: PlanDocument) -> set[str]:
    """Names of the loads that only feed steps before the tool. The tool never reads them."""
    read = {i for s in plan.steps if _is_before(s) for i in s.inputs}
    return {o.name for s in plan.steps if s.op == "load" for o in s.outputs if o.name in read}


# ------------------------------------------------------------------ context


@dataclass
class _Ctx:
    """What the writer looks up in a plan: words, weights, outputs by name."""

    plan: PlanDocument
    words: _Words

    def __post_init__(self) -> None:
        self.inspect = self.plan.mode == "inspect"
        self.made: dict[str, Output] = {}
        self.maker: dict[str, Step] = {}
        for s in self.plan.steps:
            for o in s.outputs:
                self.made[o.name] = o
                self.maker[o.name] = s
        self.weights = {
            o.name: s
            for s in self.plan.steps
            if s.op == "load" and "weight" in s.title.lower()
            for o in s.outputs[:1]
        }

    def op_text(self, step: Step) -> str | None:
        """The text the spec gives for what the step does, when the plan holds the spec."""
        for node in (self.plan.spec or {}).get("nodes") or []:
            if isinstance(node, dict) and node.get("id") == step.id and node.get("op"):
                return str(node["op"]).rstrip(".")
        return None

    def cases(self, step: Step) -> list[str]:
        """The cases the spec gives for the formula of a step, when it gives two or more."""
        return self.case_list(step)[0]

    def case_list(self, step: Step) -> tuple[list[str], str | None]:
        """The case names of a step, and the one the plan marks as taken by this run, if any."""
        for node in (self.plan.spec or {}).get("nodes") or []:
            if isinstance(node, dict) and node.get("id") == step.id:
                formula = node.get("formula")
                found = formula.get("cases") if isinstance(formula, dict) else None
                rows = [c for c in found or [] if isinstance(c, dict) and c.get("when")]
                names = [str(c["when"]) for c in rows]
                if not (1 < len(names) <= 5) or any("\\" in n for n in names):
                    return [], None
                marked = [str(c["when"]) for c in rows if c.get("chosen")]
                return names, marked[0] if len(marked) == 1 else None
        return [], None

    def symbol(self, name: str) -> str:
        """The symbol of an array, else the title of the step that makes it, quoted."""
        out = self.made.get(name)
        if out is not None and out.symbol:
            return out.symbol
        step = self.maker.get(name)
        return f"“{_source_label(step)}”" if step is not None else name

    def weighted_by(self, step: Step) -> str | None:
        used = [self.symbol(i) for i in step.inputs if i in self.weights]
        return _join(used) if used else None

    def size(self, dim: str, step: Step | None = None) -> int | None:
        """The length of a dimension, from the arrays the step reads, else from the plan."""
        if step is not None:
            for name in step.inputs:
                out = self.made.get(name)
                for d in out.dims if out is not None else []:
                    if d.name == dim and d.size is not None:
                        return d.size
        return self.words.sizes.get(dim) if self.inspect else None

    def counted(self, dim: str, step: Step | None = None) -> str:
        size = self.size(dim, step) if self.inspect else None
        return self.words.counted(dim, size) if size is not None else self.words.plural(dim)


# ------------------------------------------------------------------ the steps


def _own_labels(step: Step, labels: list[str] | None) -> list[str] | None:
    """The labels a step introduces. The mean and the quantiles are siblings that write one
    table: the mean step introduces ``mean`` and the order statistics the rest."""
    if not labels or "mean" not in labels:
        return labels
    if step.order_statistic:
        return [x for x in labels if x != "mean"] or None
    if step.op == "reduce" and "mean" in step.title.lower():
        return ["mean"]
    return labels


def _changes(step: Step, made: dict[str, Output], words: _Words) -> list[str]:
    phrases: list[str] = []
    reduced = [t.dim for t in step.transform if t.kind == "reduce"]
    laid = [t.dim for t in step.transform if t.kind == "broadcast"]
    for t in step.transform:
        if t.kind == "reduce":
            if t.dim == reduced[0]:  # one phrase for all the reduced dimensions, at the first
                phrases.append(f"reduces {words.many(reduced)}")
        elif t.kind == "contract-into":
            keys = [u.dim for u in step.transform if u.kind == "introduce" and u.into == t.into]
            if keys:  # a key of several columns: the first is the target, the others follow it
                if t is not next(u for u in step.transform if u.into == t.into):
                    continue
                names = _join([str(t.into), *keys])
                phrases.append(f"contracts {words(t.dim)} ({t.dim}) into the target keys {names}")
                continue
            more = (
                f", and one cell may fall into more than one {words(str(t.into))}"
                if t.overlap
                else ""
            )
            phrases.append(f"contracts {words(t.dim)} into {words(str(t.into))}{more}")
        elif t.kind == "broadcast":
            if t.dim == laid[0]:  # one phrase for all the dimensions an operand is laid over
                phrases.append(f"lays an operand over {words.many(laid)} without data")
        elif t.kind == "introduce":
            if t.into:  # a column of the key a contraction goes into
                continue
            labels = _own_labels(step, words.values.get(t.dim))
            if labels:
                phrases.append(f"introduces {words(t.dim)} with the values {_join(labels)}")
            elif t.size is not None:
                phrases.append(f"introduces {words(t.dim)} with {_values(t.size)}")
            else:
                phrases.append(f"introduces {words(t.dim)}")
        elif t.kind == "select":
            if step.op == "join" and t.by != "data":  # the rows of several inputs on one dimension
                size = f" ({_values(t.size)})" if t.size is not None else ""
                phrases.append(f"joins the rows of its inputs on {words(t.dim)}{size}")
            elif t.by == "data":
                phrases.append(f"selects {words(t.dim)} by the values of {t.decided_by}")
            elif t.size is not None:
                phrases.append(f"keeps {_values(t.size)} of {words(t.dim)}")
            else:
                phrases.append(f"selects {words(t.dim)}")
    if step.couples:
        phrases.append(
            f"couples {words.many(step.couples)}: each output cell may depend on every input "
            "cell along them, and the plan claims nothing about the inside"
        )
    named = {t.dim for t in step.transform}
    seen: dict[str, set[int]] = {}
    for name in step.inputs:
        if name in made:
            for d in made[name].dims:
                if d.size is not None:
                    seen.setdefault(d.name, set()).add(d.size)
    if step.outputs:
        for d in step.outputs[0].dims:
            before = seen.get(d.name, set())
            if d.name in named or d.size is None or len(before) != 1:  # disagreeing inputs: silent
                continue
            (was,) = before
            if was != d.size:
                phrases.append(
                    f"changes the length of {words(d.name)} from {_count(was)} to {_count(d.size)}"
                )
    return phrases


def _removed(step: Step) -> list[str]:
    return [t.dim for t in step.transform if t.kind in ("contract-into", "reduce")]


def _is_quiet(step: Step) -> bool:
    """A step that changes no value and removes no dimension: a stack, an attach, a write."""
    return step.op in QUIET_KINDS and not _removed(step) and not step.couples


def _is_mean(step: Step) -> bool:
    return step.op in ("reduce", "statistic") and (
        "mean" in (step.formula.split("=")[0] if step.formula else "")
        or (step.op == "reduce" and "mean" in step.title.lower())
    )


_MEAN_WORD = re.compile(r"\b(mean|average|avg)\b", re.IGNORECASE)


def _says_mean(step: Step) -> bool:
    """True when a step calls itself a mean: the word, or a ``mean(...)`` call in its formula.

    The step's label and the call in its formula are the only things that tell a mean from a
    sum, since both are a ``contract`` operation. A step that does not say so stays a sum.
    """
    return bool(_MEAN_WORD.search(step.title or "")) or bool(
        re.search(r"\b(mean|average|avg)\s*\(", step.formula or "", re.IGNORECASE)
    )


def _quantile_labels(step: Step, words: _Words) -> list[str] | None:
    """The quantiles of a step: the labels it introduces, else the list the plan holds."""
    for t in step.transform:
        if t.kind == "introduce" and not t.into:
            labels = _own_labels(step, words.values.get(t.dim))
            if labels:
                return labels
    given = step.params.get("quantiles")
    if isinstance(given, list) and given:
        return [f"{q:g}" if isinstance(q, float) else str(q) for q in given]
    return None


@dataclass
class _Take:
    """A step that takes a mean or order statistics across a dimension."""

    step: Step
    what: str
    across: list[str]
    by: str | None = None


def _take(step: Step, ctx: _Ctx) -> _Take | None:
    reduced = [t.dim for t in step.transform if t.kind == "reduce"]
    if not reduced or _imperative(step) is not None:
        return None
    if step.order_statistic or step.params.get("quantiles"):
        labels = _quantile_labels(step, ctx.words)
        what = f"the quantiles {_join(labels)}" if labels else "the order statistics"
    elif _is_mean(step):
        what = "the mean"
    else:
        return None
    return _Take(step, what, reduced, ctx.weighted_by(step))


def _across(ctx: _Ctx, step: Step, dims: list[str]) -> str:
    parts = []
    for d in dims:
        size = ctx.size(d, step) if ctx.inspect else None
        parts.append(
            f"the {ctx.words(d)}"
            if size == 1
            else f"the {ctx.words.counted(d, size)}"
            if size is not None
            else f"the {ctx.words.plural(d)}"
        )
    return "across " + _join(parts)


def _noun_title(step: Step) -> str:
    return _label(step).split(" (")[0]


def _contract(step: Step, ctx: _Ctx) -> str | None:
    """The clause of a step that contracts a dimension into another one."""
    cs = [t for t in step.transform if t.kind == "contract-into"]
    if not cs:
        return None
    c = cs[0]
    words = ctx.words
    keys = [u.dim for u in step.transform if u.kind == "introduce" and u.into == c.into]
    sizes = ctx.size(str(c.into), step) if ctx.inspect else None
    if step.op == "contract" and _says_mean(step):
        verb, noun = "averages", "the " + ctx.words.plural(c.dim)
    elif step.op == "contract":
        verb, noun = "sums the values of", "the " + ctx.words.plural(c.dim)
    elif step.op == "resample" and re.search(r"\bmean", step.formula or _label(step)):
        verb, noun = "averages", "the " + words.plural(c.dim)
    else:
        verb, noun = "contracts", "the " + words.plural(c.dim)
    if keys:
        target = f"into the target keys {_join([str(c.into), *keys])}"
    elif sizes is not None and sizes > 1:
        target = f"of each of the {words.counted(str(c.into), sizes)}"
    else:
        target = f"of each {words(str(c.into))}"
    if verb == "contracts" and not keys:
        target = f"into {words(str(c.into))}"
    text = f"{verb} {noun} {target}"
    if c.overlap:
        text += f", where one cell may fall into more than one {words(str(c.into))}"
    by = ctx.weighted_by(step)
    if by:
        text += f", weighted by {by}"
        if step.op == "contract" and step.note:
            text += f" under the rule {step.note}"
    return text


def _verb(step: Step, ctx: _Ctx, made: dict[str, Output]) -> str:
    """The verb phrase of one step, from its kind and its declared properties."""
    contract = _contract(step, ctx)
    if contract is not None:
        return contract
    other = [p for p in _changes(step, made, ctx.words) if not p.startswith("contracts")]
    if ctx.plan.document is not None and not step.meaning and not step.formula_tex:
        return (
            f"is the step “{_label(step)}”, a {step.op} step that okasa's copy of the op "
            "registry does not know"
        )
    spoken = _imperative(step)
    if spoken is not None:
        return _join([spoken, *other]) if step.formula else spoken
    meaning = step.meaning
    if meaning:
        return _lower(meaning.rstrip("."))
    reduced = [t.dim for t in step.transform if t.kind == "reduce"]
    if reduced and all(p.startswith(("reduces", "introduces")) for p in other):
        what = ctx.op_text(step)
        if what and re.match(r"(the|a|an) ", what) and ", then" not in what:
            # the text names what is taken: the count of members is not a thing reduced
            ranges = re.search(r"\b(over|across|of each|per|for each)\b", what)
            where = "" if ranges else f" {_across(ctx, step, reduced)}"
            return f"takes {what}{where}"
        tail = f", which the plan describes as “{what}”" if what else ""
        by = f"by the step “{_label(step)}”"
        return f"reduces {_across(ctx, step, reduced)[7:]} {by}{tail}"
    head = f"applies the step “{_label(step)}”"
    return f"{head}, which {_join(other)}" if other else head


def _formula(step: Step) -> str:
    return f" ({step.formula})" if step.formula and step.op not in FILE_KINDS else ""


def _case_text(step: Step, ctx: _Ctx) -> str:
    """The cases of a step, in the plan's words. Which one a run takes is a choice of its config.

    When the plan marks the case the config chose, only that case is named. Else the list stays
    and the sentence says that the plan does not tell which case this run takes."""
    names, chosen = ctx.case_list(step)
    if not names:
        return ""
    if chosen is not None:
        return f", with the formula of the case “{chosen}”"
    listed = _join([f"“{n}”" for n in names])
    return (
        f", with a formula for each case the plan names: {listed}, "
        "and the plan does not say which case this run takes"
    )


def _join_formula(what: str, step: Step) -> str:
    return f"{what} ({step.formula})" if step.formula else what


def _flow(plan: PlanDocument, ctx: _Ctx) -> list[str]:
    """The operations in the order the run takes them.

    A step that changes no value (a read, a stack, a write) is a clause in front of the next
    operation, or in the last sentence when nothing follows it. So no order is implied that the
    plan does not state.
    """
    ops = [s for s in plan.steps if s.op not in ("load", "check") and not _is_before(s)]
    made: dict[str, Output] = {
        o.name: o for s in plan.steps if s.op == "load" or _is_before(s) for o in s.outputs
    }
    read = {i for s in plan.steps for i in s.inputs}
    summary: set[str] = set()
    # items in run order: ("quiet", step) or ("loud", [steps])
    items: list[tuple[str, Any]] = []
    for step in ops:
        if (
            plan.document is not None
            and step.op == "reduce"
            and not step.formula
            and not any(o.name in read for o in step.outputs)
        ):  # a summary for the manifest: it makes no value of the product
            summary.add(step.id)
            items.append(("quiet", step))
        elif _is_quiet(step):
            items.append(("quiet", step))
        else:
            last = items[-1] if items else None
            t = _take(step, ctx)
            u = _take(last[1][0], ctx) if last and last[0] == "loud" else None
            if (
                last
                and last[0] == "loud"
                and t is not None
                and u is not None
                and last[1][0].inputs == step.inputs
                and u.across == t.across
            ):
                last[1].append(step)
            else:
                items.append(("loud", [step]))
    # an attach step joins the sentence of the step that makes its operand
    attach: dict[int, list[Step]] = {}
    for k, (kind, value) in list(enumerate(items)):
        if kind != "quiet":
            continue
        for name in value.operands:
            maker = ctx.maker.get(name)
            at = next(
                (
                    j
                    for j, (kd, v) in enumerate(items)
                    if kd == "loud" and maker in v and len(v) == 1 and _take(v[0], ctx) is None
                ),
                None,
            )
            if at is not None and at < k:
                attach.setdefault(at, []).append(value)
                items[k] = ("done", value)
                break
    loud_ids = [k for k, (kd, _v) in enumerate(items) if kd == "loud"]
    sentences: list[str] = []
    pending: list[Step] = []
    n_loud = 0
    for k, (kind, value) in enumerate(items):
        if kind == "quiet":
            pending.append(value)
            continue
        if kind != "loud":
            continue
        group: list[Step] = value
        trailing = any(kd == "quiet" for kd, _v in items[k + 1 :])
        final = k == loud_ids[-1] and not trailing and n_loud > 1
        if pending:
            clauses = _quiet_clauses(pending, summary)
            lead = f"After it {_join(clauses)}, it"
            pending = []
        elif n_loud == 0:
            lead = "It first"
        elif final:
            lead = "Finally, it"
        else:
            lead = "It then" if n_loud % 2 else "Next, it"
        n_loud += 1
        takes = [_take(x, ctx) for x in group]
        if all(t is not None for t in takes) and takes[0] is not None:
            same = len({t.by for t in takes if t}) == 1
            parts = [
                _join_formula(t.what, t.step) + ("" if same or not t.by else f" weighted by {t.by}")
                for t in takes
                if t
            ]
            by = f", weighted by {takes[0].by}" if same and takes[0].by else ""
            sentences.append(
                f"{lead} takes {_join(parts)} {_across(ctx, group[0], takes[0].across)}{by}."
            )
        else:
            step = group[0]
            take = takes[0]
            if take is not None:
                text = f"takes {_join_formula(take.what, step)}"
                text += f" {_across(ctx, step, take.across)}"
                text += f", weighted by {take.by}" if take.by else ""
                extra = [p for p in _changes(step, made, ctx.words) if p.startswith("introduces")]
                text = _join([text, *[p for p in extra if "values" not in p]])
            else:
                text = _verb(step, ctx, made) + _formula(step) + _case_text(step, ctx)
                for extra_step in attach.get(k, []):
                    spoken = _imperative(extra_step) or f"carries out “{_label(extra_step)}”"
                    text += f", and it {spoken}{_formula(extra_step)}"
            sentences.append(f"{lead} {text}.")
        for x in group:
            for o in x.outputs:
                made[o.name] = o
    if pending:
        lead = "Finally, it" if n_loud else "The run"
        clauses = _quiet_clauses(pending, summary)
        plain = [c for c in clauses if "," not in c]
        folded = [c for c in clauses if "," in c]
        if len(clauses) > 1 and folded:  # a comma inside a clause makes a joined list hard to parse
            first = plain or folded[:1]
            sentences.append(f"{lead} {_join(first)}.")
            rest = folded if plain else folded[1:]
            sentences.extend(f"It also {c}." for c in rest)
        else:
            sentences.append(f"{lead} {_join(clauses)}.")
    return sentences


def _quiet_clauses(steps: list[Step], summary: set[str]) -> list[str]:
    """One clause for each step that changes no value, with its formula."""
    clauses = []
    for step in steps:
        spoken = _imperative(step)
        if step.id in summary and step.meaning:
            text = _lower(step.meaning.rstrip("."))
        elif spoken is not None:
            text = spoken
        elif step.meaning:
            text = _lower(step.meaning.rstrip("."))
        else:
            text = f"carries out the step “{_label(step)}”"
        clauses.append(text + _formula(step))
    return clauses


# ------------------------------------------------------------------ inputs


def _link(ctx: _Ctx, out: Output) -> str | None:
    """What a weights array links, from the contraction that reads it."""
    for step in ctx.plan.steps:
        if out.name not in step.inputs:
            continue
        for t in step.transform:
            names = {d.name for d in out.dims}
            if t.kind == "contract-into" and t.dim in names and t.into in names:
                into = str(t.into)
                return (
                    f"which link the {ctx.counted(t.dim, step)} to the {ctx.counted(into, step)}"
                    if ctx.inspect
                    else f"which link {ctx.words(t.dim)} to {ctx.words(into)}"
                )
    return None


def _shape(out: Output, ctx: _Ctx) -> str:
    """``with 500 impact regions and 90 years, for one batch and one scenario``."""
    if not out.dims:
        return ""
    words = ctx.words
    if not ctx.inspect:
        return f"with the dimensions {_join([words(d.name) for d in out.dims])}"
    many, one, unsized = [], [], []
    for d in out.dims:
        if d.ragged_over:
            many.append(f"{words.plural(d.name)} ({d.size_text})")
        elif d.size == 1:
            one.append(words(d.name))
        elif d.size is None:
            unsized.append(words.plural(d.name))
        else:
            many.append(words.counted(d.name, d.size))
    text = f"with {_join(many)}" if many else ""
    if unsized:
        gap = f"the {_join(unsized)}, whose number the plan does not hold"
        text += f", and {gap}" if many else f"with {gap}"
    if one:
        text += (", " if many else "") + ("for one " if many else "with one ") + _join(one)
    return text


@dataclass
class _Input:
    label: str
    out: Output | None
    weights: bool

    def name(self, ctx: _Ctx) -> str:
        text = _the(self.label)
        symbol = self.out.symbol if self.out is not None and self.weights else None
        if symbol and symbol not in self.label.split(" "):
            text += f" {symbol}"
        if self.out is not None and self.out.file:
            text += f" ({PurePosixPath(self.out.file).name})"
        return text


def _inputs(plan: PlanDocument, ctx: _Ctx) -> str | None:
    skipped = _before_loads(plan)
    items: list[_Input] = []
    for step in (s for s in plan.steps if s.op == "load"):
        out = step.outputs[0] if step.outputs else None
        if out is not None and out.name in skipped:
            continue
        items.append(_Input(_source_label(step), out, bool(out and out.name in ctx.weights)))
    for _step, out in _before_inputs(plan):
        items.append(_Input(_node_label(plan, out.name), out, False))
    if not items:
        return None
    groups: list[tuple[list[_Input], str]] = []
    for item in items:
        link = _link(ctx, item.out) if item.out is not None and item.weights else None
        shape = link or (_shape(item.out, ctx) if item.out is not None else "")
        if groups and shape and groups[-1][1] == shape and not link:
            groups[-1][0].append(item)
        else:
            groups.append(([item], shape))
    texts = []
    for members, shape in groups:
        names = _join([m.name(ctx) for m in members])
        if not shape:
            texts.append(names)
        elif len(members) > 1:
            texts.append(f"{names}, each {shape}")
        elif shape.startswith("which"):
            texts.append(f"{names}, {shape}")
        else:
            texts.append(f"{names} {shape}")
    out_text = []
    for i in range(0, len(texts), 2):
        lead = "The run reads" if i == 0 else "It also reads"
        out_text.append(f"{lead} {', and '.join(texts[i : i + 2])}.")
    return " ".join(out_text)


def _dim_notes(plan: PlanDocument, ctx: _Ctx) -> str | None:
    """A note of the plan on the meaning of a dimension it names, in the plan's words, once."""
    out = []
    for note in (plan.spec or {}).get("notes") or []:
        m = re.match(r"The meaning of (.+?) is (.*)", str(note))
        if not m:
            continue
        names = [n.strip() for n in m.group(1).split(",")]
        if not all(n in ctx.words.words for n in names):
            continue
        said = _join([f"{ctx.words(n)} ({n})" for n in names])
        rest = re.sub(r"\s*\([^()]*\)\.?$", "", m.group(2)).rstrip(".")
        out.append(f"The meaning of {said} is {rest}.")
    return " ".join(out) if out else None


def _producers(plan: PlanDocument, ctx: _Ctx) -> str | None:
    """Steps that made an input before the tool read it.

    A step that the plan draws before the tool is a producer of the input it hands over.
    Inputs with the same producer share a sentence.
    """
    found: dict[tuple[str, str, str | None], list[str]] = {}

    def add(source: str, title: str, by: str | None, name: str) -> None:
        names = found.setdefault((source, title, by), [])
        if name not in names:
            names.append(name)

    for step, out in _before_inputs(plan):
        name = _the(_node_label(plan, out.name))
        for item in _chain(plan, step):
            add("unknown" if item.commutes == "unknown" else "declared", item.title, None, name)
    for step in plan.steps:
        for p in step.produced_by:
            add(p.source, p.title, p.by, _the(_source_label(step)))
    sentences = []
    for (source, title, by), names in found.items():
        who = _join(names)
        if source == "unknown":
            sentences.append(
                f"Before the tool, a step that the plan does not describe makes {who}: {title}."
            )
        else:
            by_text = f" ({by})" if by else ""
            sentences.append(f"Before the tool, “{title}”{by_text} makes {who}.")
    return " ".join(sentences) if sentences else None


# ------------------------------------------------------------------ order


@dataclass
class _Noun:
    text: str
    plural: bool


def _noun(step: Step, ctx: _Ctx) -> _Noun:
    """A step as a noun phrase, from its kind and its declared properties."""
    if step.op == "contract" and _removed(step):
        over = ctx.words.many(_removed(step))
        return _Noun("the weighted sum" if ctx.weighted_by(step) else f"the sum over {over}", False)
    take = _take(step, ctx)
    if take is not None:
        mean = take.what.startswith("the mean")
        return _Noun("the mean" if mean else "the quantiles", not mean)
    title = _noun_title(step)
    if _imperative(step) is not None or step.op == "load" or re.search(r"[,:]", title):
        return _Noun(f"“{_label(step)}”", False)
    return _Noun(f"the {title}", title.endswith("s") and not title.endswith("ss"))


def _nouns(steps: list[Step], ctx: _Ctx) -> list[_Noun]:
    """The nouns of some steps. Two steps with one noun are told apart by their titles."""
    found = [_noun(s, ctx) for s in steps]
    texts = [n.text for n in found]
    return [
        _Noun(f"“{_label(s)}”", False) if texts.count(n.text) > 1 else n
        for s, n in zip(steps, found, strict=True)
    ]


def _noun_list(nouns: list[_Noun]) -> str:
    return _join([n.text for n in nouns])


def _no_sentence(subjects: list[_Noun], others: list[_Noun], where: str, source: str) -> str:
    """Steps that do not commute with others: the negation is in every form."""
    plural = len(subjects) > 1 or subjects[0].plural
    taken = "are taken" if plural else "is taken"
    if plural:
        rest = {1: "do not commute with it", 2: "commute with neither"}.get(
            len(others), "commute with none of them"
        )
    else:
        rest = {1: "does not commute with it", 2: "does not commute with either of them"}.get(
            len(others), "does not commute with any of them"
        )
    tail = f", as the {source} states" if source != "plan" else ""
    return f"{_cap(_noun_list(subjects))} {taken} {where} {_noun_list(others)} and {rest}{tail}."


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _lineage(plan: PlanDocument, step: Step, ahead: bool) -> list[Step]:
    """Every aggregation on the lineage of a step that commutes with a weighted sum."""
    made_by = {o.name: s for s in plan.steps for o in s.outputs}
    readers: dict[str, list[Step]] = {}
    for s in plan.steps:
        for i in s.inputs:
            readers.setdefault(i, []).append(s)
    order = {s.id: i for i, s in enumerate(plan.steps)}
    seen: set[str] = set()
    queue = (
        [r for o in step.outputs for r in readers.get(o.name, [])]
        if ahead
        else [made_by[i] for i in step.inputs if i in made_by]
    )
    found: list[Step] = []
    while queue:
        current = queue.pop(0)
        if current.id in seen:
            continue
        seen.add(current.id)
        if current.commutes in ("yes", "when") and _removed(current):
            found.append(current)
        if ahead:
            queue += [r for o in current.outputs for r in readers.get(o.name, [])]
        else:
            queue += [made_by[i] for i in current.inputs if i in made_by]
    return sorted(found, key=lambda x: order[x.id])


def _config_order(plan: PlanDocument, ctx: _Ctx) -> list[str]:
    """What a config plan holds of the order: steps that do not commute, and conditions."""
    groups: dict[tuple[str, tuple[str, ...]], list[Step]] = {}
    plain: list[Step] = []
    for step in plan.steps:
        if step.commutes != "no":
            continue
        before = _lineage(plan, step, False)
        after = [] if before else _lineage(plan, step, True)
        others, where = (before, "after") if before else (after, "before")
        if others:
            groups.setdefault((where, tuple(o.id for o in others)), []).append(step)
        else:
            plain.append(step)
    by_id = {s.id: s for s in plan.steps}
    out = []
    for (where, ids), subjects in groups.items():
        out.append(
            _no_sentence(
                _nouns(subjects, ctx),
                _nouns([by_id[i] for i in ids], ctx),
                where,
                "plan",
            )
        )
    for step in plain:
        noun = _noun(step, ctx)
        out.append(f"{_cap(noun.text)} {'do' if noun.plural else 'does'} not commute with a sum.")
    return out + _when_sentences(plan, ctx)


def _when_sentences(plan: PlanDocument, ctx: _Ctx) -> list[str]:
    """One sentence for each condition that is not settled.

    A step that commutes with a weighted sum only under a condition gives the same values
    in either order only if the condition holds. A plan does not settle a condition, so the
    text says so, with the sentence of the vocabulary.
    """
    from okasa.vocab import conditions

    sentences = conditions()
    users: dict[str, list[Step]] = {}
    for step in plan.steps:
        if step.commutes != "when":
            continue
        for condition in step.conditions:
            users.setdefault(condition, []).append(step)
    out = []
    for condition, steps in users.items():
        what = sentences.get(condition, condition)
        nouns = _nouns(steps, ctx)
        sums = all(_removed(s) for s in steps)
        out.append(_condition_sentence(nouns, what, "plan", len(steps) > 1 and sums))
    return out


def _condition_sentence(nouns: list[_Noun], what: str, source: str, either: bool) -> str:
    plural = len(nouns) > 1 or nouns[0].plural
    if plural:
        what = re.sub(r"\bit (\w+)s\b", r"they \1", what)
    order = (
        "in either order"
        if either or len(nouns) > 1
        else "before or after a weighted sum over another axis"
    )
    return (
        f"{_cap(_noun_list(nouns))} {'give' if plural else 'gives'} the same values {order} "
        f"only if {what}. The {source} does not settle it."
    )


# ------------------------------------------------------------------ the rest


def _results(plan: PlanDocument) -> str | None:
    files = [
        PurePosixPath(o.file).name for s, o in plan.output_files() if o.file and not _is_before(s)
    ]
    if not files:
        return None
    return f"The run writes {_join(list(dict.fromkeys(files)))}."


def _settings(plan: PlanDocument, config: dict[str, dict[str, str]]) -> str | None:
    """Config keys and values by operation, for ``verbose``."""
    sentences = []
    for step in plan.steps:
        values = config.get(step.id, {})
        if not values:
            continue
        name = _source_label(step) if step.op == "load" else _label(step)
        pairs = ", ".join(f"{k} = {v}" for k, v in values.items())
        sentences.append(f"For “{name}”: {pairs}.")
    if not sentences:
        return None
    return "The config settings read by the plan are listed by operation. " + " ".join(sentences)


def _gaps(plan: PlanDocument) -> str | None:
    """What the plan misses, or that it states every step. No step label, no key."""
    if plan.complete is None:
        return None
    if plan.complete:
        return "The plan states every step the run takes."
    n = len(plan.gaps)
    texts = [g.text.rstrip(".") + "." for g in plan.gaps]
    if n == 1:
        return f"The plan is not complete. {texts[0]}"
    head = (
        "The plan is not complete, so this description may leave out or misplace a step of "
        f"the run. It records {_count(n)} gaps."
    )
    return " ".join([head, *texts])


def _config_noun(plan: PlanDocument) -> str:
    """``spec file`` for the plan of a spec, else ``config file``."""
    return "spec file" if plan.tool.adapter == "spec" else "config file"


def _opening(plan: PlanDocument) -> str:
    """The tool, its version, the source of the plan and its mode, in two sentences."""
    version = plan.tool.version if plan.tool.version and plan.tool.version != "?" else None
    tool = plan.tool.name + (f" ({version})" if version else "")
    name = PurePosixPath(plan.config.path).name
    what = f"the {_config_noun(plan)}"
    if plan.document is not None:
        doc = plan.document
        file = PurePosixPath(doc.path).name
        written = "before the run starts" if plan.source == "planned" else "after the run ended"
        kind = "dry run" if plan.source == "planned" else "manifest"
        schema = (
            "the draft schema"
            if doc.schema_version == "draft"
            else f"schema version {doc.schema_version}"
        )
        facts = f"written {written}, {schema}"
        if doc.ops_list_version is not None:
            facts += f", op list {doc.ops_list_version}"
        if doc.contract:
            facts += (
                f", {'draft contract' if doc.contract == 'draft' else 'contract ' + doc.contract}"
            )
        return (
            f"This paragraph describes a run of {tool} as the {kind} {file} states it ({facts}). "
            f"okasa {plan.okasa_version} read that document and no data file, so the text "
            "states no sizes."
        )
    sizes = (
        "from that file and the files it names, so the sizes come from them"
        if plan.mode == "inspect"
        else "from that file alone, without reading the input files, so the text states no sizes"
    )
    return (
        f"This paragraph describes a run of {tool} as {what} {name} states it. "
        f"okasa {plan.okasa_version} wrote it in {plan.mode} mode {sizes}."
    )


def methods_paragraph(plan: PlanDocument, *, verbose: bool = False) -> str:
    """One paragraph of prose for a methods section, from the fields of a plan.

    Parameters
    ----------
    verbose
        Add the config keys with their values, and write the full SHA-256 of the config file
        and of the call file. The plain text gives the first 12 characters of the config hash.
    """
    if plan.document is not None:
        from okasa.provenance.docmethods import document_paragraph

        return document_paragraph(plan, verbose=verbose)
    ctx = _Ctx(plan, _Words(plan))
    parts = [
        _opening(plan),
        _inputs(plan, ctx),
        _dim_notes(plan, ctx),
        _producers(plan, ctx),
        " ".join(_flow(plan, ctx)),
        " ".join(_config_order(plan, ctx)),
        _gaps(plan),
        stated_methods(plan),
        _results(plan),
        _settings(plan, _config_values(plan)) if verbose else None,
    ]
    text = [p for p in parts if p]
    if verbose:
        text.append(f"The {_config_noun(plan)} has the SHA-256 hash {plan.config.sha256}.")
        if plan.call is not None:
            call = PurePosixPath(plan.call.path).name
            text.append(f"The call file {call} has the SHA-256 hash {plan.call.sha256}.")
    else:
        text.append(
            f"The {_config_noun(plan)} is identified by the first {SHORT_HASH} characters of its "
            f"SHA-256 hash, {plan.config.sha256[:SHORT_HASH]}."
        )
        if plan.call is not None:
            text.append(f"The call arguments are in the file {PurePosixPath(plan.call.path).name}.")
    return " ".join(text)
